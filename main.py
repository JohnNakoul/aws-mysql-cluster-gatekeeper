import time
import asyncio
from pathlib import Path

from init import get_aws_credentials, create_session, install_requirements
from instances import (
    create_key_pair,
    create_security_groups,
    launch_mysql_cluster,
    launch_proxy,
    launch_gatekeeper
)

def wait_for_ip(instance):
    instance.wait_until_running()
    instance.reload()
    while not instance.public_ip_address:
        time.sleep(2)
        instance.reload()
    return instance.public_ip_address

def wait_for_setup_completion(instances, key_name, timeout=300, poll_interval=15):
    import paramiko

    BASE_DIR = Path(__file__).resolve().parent
    key_path = BASE_DIR / f"{key_name}.pem"

    targets = [
        ("Manager", instances.get("mysql_manager")),
        ("Worker 1", instances.get("mysql_worker1")),
        ("Worker 2", instances.get("mysql_worker2")),
    ]

    for node_name, instance in targets:
        if not instance:
            continue

        ip = instance.public_ip_address
        print(f"Waiting for {node_name} setup to finish ({ip})...")

        start_time = time.time()

        while time.time() - start_time < timeout:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

            try:
                ssh.connect(ip, username="ubuntu", key_filename=str(key_path), timeout=10)
                check_cmd = (
                    "test -f /home/ubuntu/setup_complete.txt "
                    "&& mysqladmin ping -uroot -proot123 --silent"
                )
                stdin, stdout, stderr = ssh.exec_command(check_cmd)
                exit_status = stdout.channel.recv_exit_status()

                if exit_status == 0:
                    print(f"{node_name} is ready.")
                    ssh.close()
                    break

            except Exception as e:
                print(f"Still waiting for {node_name}: {e}")

            finally:
                try:
                    ssh.close()
                except Exception:
                    pass

            time.sleep(poll_interval)
        else:
            raise TimeoutError(f"Timed out waiting for {node_name} setup to complete")

def run_standalone_benchmark(ip, key_name, node_name="Instance"):
    import paramiko
    
    print(f"\nRunning Standalone Benchmark on {node_name} ({ip})")
    BASE_DIR = Path(__file__).resolve().parent
    key_path = BASE_DIR / f"{key_name}.pem"
    
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    try:
        retries = 0
        while retries < 10:
            try:
                ssh.connect(ip, username='ubuntu', key_filename=str(key_path), timeout=10)
                break
            except:
                time.sleep(10)
                retries += 1
        
        print(f"Preparing DB on {node_name}:")
        prepare_cmd = (
            "sudo sysbench /usr/share/sysbench/oltp_read_only.lua "
            "--mysql-db=sakila --mysql-user=root --mysql-password=root123 prepare"
        )
        ssh.exec_command(prepare_cmd)
        time.sleep(5) 
        
        print(f"Running benchmark on {node_name}:")
        run_cmd = (
            "sudo sysbench /usr/share/sysbench/oltp_read_only.lua "
            "--mysql-db=sakila --mysql-user=root --mysql-password=root123 run"
        )
        stdin, stdout, stderr = ssh.exec_command(run_cmd)
        
        output = stdout.read().decode()
        print(f"\nBenchmark results: {node_name}")
        print(output)
        print("--------------------------------------\n")
        ssh.close()
        
    except Exception as e:
        print(f"Failed to run benchmark on {node_name}: {e}")

def main():
    start_time = time.time()
    
    print("Initializing setup and installing requirements")
    install_requirements("requirements.txt")
    
    from scripts.setup_replication import configure_replication
    from benchmark import benchmark_gatekeeper
    from cleanup import cleanup_instances_lb

    instances_to_cleanup = []
    proxy_instance = None
    gk_instance = None
    security_groups = {}
    
    try:
        credentials = get_aws_credentials()
        session, ec2, ec2_client = create_session(credentials)
        
        key_name = create_key_pair(ec2_client)
        security_groups = create_security_groups(ec2, ec2_client)
        
        print("\nLaunching MySQL cluster")
        db_instances = launch_mysql_cluster(ec2, security_groups, key_name)
        instances_to_cleanup.extend(db_instances.values())
        
        print("Waiting for DB IPs")
        manager_public_ip = wait_for_ip(db_instances['mysql_manager'])
        worker1_public_ip = wait_for_ip(db_instances['mysql_worker1'])
        worker2_public_ip = wait_for_ip(db_instances['mysql_worker2'])

        manager_private_ip = db_instances['mysql_manager'].private_ip_address
        worker1_private_ip = db_instances['mysql_worker1'].private_ip_address
        worker2_private_ip = db_instances['mysql_worker2'].private_ip_address
        
        print("Waiting for MySQL/Sakila installation to complete")
        wait_for_setup_completion(db_instances, key_name)

        print("\nRunning standalone benchmarks on all nodes")
        benchmark_targets = [
            ("Manager", manager_public_ip),
            ("Worker 1", worker1_public_ip),
            ("Worker 2", worker2_public_ip)
        ]

        for node_name, node_ip in benchmark_targets:
            run_standalone_benchmark(node_ip, key_name, node_name)

        print("\nConfiguring MySQL replication")
        configure_replication(db_instances, key_name)

        proxy_instance = launch_proxy(
            ec2, 
            security_groups, 
            key_name, 
            manager_private_ip, 
            worker1_private_ip, 
            worker2_private_ip
        )
        proxy_public_ip = wait_for_ip(proxy_instance)
        proxy_private_ip = proxy_instance.private_ip_address
        print(f"Proxy public IP: {proxy_public_ip}")

        gk_instance = launch_gatekeeper(ec2, security_groups, key_name, proxy_private_ip)
        gk_public_ip = wait_for_ip(gk_instance)
        print(f"Gatekeeper IP: {gk_public_ip}")
        
        print("Waiting 60s for gatekeeper to initialize")
        time.sleep(60)

        print("\nRunning cluster benchmark (Gatekeeper)")
        asyncio.run(benchmark_gatekeeper(gk_public_ip))

    except Exception as e:
        print(f"\nAn error occurred: {e}")
        import traceback
        traceback.print_exc()
        
    finally:
        print(f"\nTotal execution time: {time.time() - start_time:.2f} seconds")
        input("\nPress Enter to terminate all resources")
        
        try:
            from cleanup import cleanup_instances_lb
            all_instances = {}
            if 'db_instances' in locals():
                all_instances.update(db_instances)
            if proxy_instance: all_instances['proxy'] = proxy_instance
            if gk_instance: all_instances['gatekeeper'] = gk_instance

            cleanup_instances_lb(ec2_client, all_instances, None, security_groups)
        except ImportError:
            print("Could not import cleanup module. Dependencies might be missing.")
        except Exception as e:
            print(f"Error during cleanup: {e}")

if __name__ == "__main__":
    main()