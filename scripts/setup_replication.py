import time
import paramiko
from pathlib import Path

def get_ssh_client(ip, key_path):
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    retries = 0
    while retries < 5:
        try:
            ssh.connect(ip, username='ubuntu', key_filename=str(key_path), timeout=10)
            return ssh
        except Exception as e:
            print(f"Connection failed ({e}).")
            time.sleep(5)
            retries += 1
    raise ConnectionError(f"Could not connect to {ip}")

def run_sql(ssh, sql, password="root123"):
    cmd = f'mysql -u root -p{password} -e "{sql}"'
    stdin, stdout, stderr = ssh.exec_command(cmd)
    exit_status = stdout.channel.recv_exit_status()
    
    output = stdout.read().decode().strip()
    error = stderr.read().decode().strip()
    
    if exit_status != 0:
        raise Exception(f"SQL Error: {error}")
    return output

def configure_replication(instances, key_name):
    manager = instances['mysql_manager']
    workers = [instances['mysql_worker1'], instances['mysql_worker2']]
    
    BASE_DIR = Path(__file__).resolve().parents[1]
    key_path = BASE_DIR / f"{key_name}.pem"    
    
    print(f"\n(Replication) Connecting to Manager ({manager.public_ip_address})")
    
    try:
        ssh_manager = get_ssh_client(manager.public_ip_address, key_path)
        
        run_sql(ssh_manager, "CREATE USER IF NOT EXISTS 'repl_user'@'%' IDENTIFIED BY 'root123';")
        run_sql(ssh_manager, "GRANT REPLICATION SLAVE ON *.* TO 'repl_user'@'%';")
        run_sql(ssh_manager, "FLUSH PRIVILEGES;")
        
        status_output = run_sql(ssh_manager, "SHOW MASTER STATUS\\G")
        
        log_file = None
        log_pos = None
        
        for line in status_output.split('\n'):
            if "File:" in line:
                log_file = line.split(':')[1].strip()
            if "Position:" in line:
                log_pos = line.split(':')[1].strip()
                
        if not log_file or not log_pos:
            raise Exception("Could not retrieve Master Log File or Position")
            
        print(f"Master Status: File={log_file}, Position={log_pos}")
        ssh_manager.close()
        
        manager_private_ip = manager.private_ip_address
        
        for i, worker in enumerate(workers):
            print(f"(Replication) Configuring Worker {i+1} ({worker.public_ip_address})")
            ssh_worker = get_ssh_client(worker.public_ip_address, key_path)
            
            cmds = [
                "STOP SLAVE;",
                f"CHANGE MASTER TO MASTER_HOST='{manager_private_ip}', MASTER_USER='repl_user', MASTER_PASSWORD='root123', MASTER_LOG_FILE='{log_file}', MASTER_LOG_POS={log_pos};",
                "START SLAVE;"
            ]
            
            for cmd in cmds:
                run_sql(ssh_worker, cmd)
            
            status = run_sql(ssh_worker, "SHOW SLAVE STATUS\\G")
            if "Slave_IO_Running: Yes" in status and "Slave_SQL_Running: Yes" in status:
                print(f"  Worker {i+1} replication active!")
            else:
                print(f"  WARNING: Worker {i+1} replication might have failed. Check logs.")
                
            ssh_worker.close()
            
    except Exception as e:
        print(f"Error setting up replication: {e}")
        raise e