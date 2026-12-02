import os
from pathlib import Path

UBUNTU_AMI = "ami-0c7217cdde317cfec"

def create_key_pair(ec2_client, key_name="mysql-cluster-key"):
    BASE_DIR = Path(__file__).resolve().parent
    key_path = BASE_DIR / f"{key_name}.pem"    
    try:
        response = ec2_client.create_key_pair(KeyName=key_name)
        with open(key_path, 'w') as f:
            f.write(response['KeyMaterial'])
        os.chmod(key_path, 0o400)
        return key_name
    except Exception as e:
        if "InvalidKeyPair.Duplicate" in str(e):
            return key_name
        raise e

def create_security_groups(ec2, ec2_client):
    vpcs = list(ec2.vpcs.all())
    vpc = vpcs[0]
    vpc_cidr = vpc.cidr_block
    
    security_groups = {}
    
    security_groups['gatekeeper'] = create_sg(ec2, vpc, "gatekeeper-sg", "Gatekeeper - Internet facing", [
        {'IpProtocol': 'tcp', 'FromPort': 22, 'ToPort': 22, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]},
        {'IpProtocol': 'tcp', 'FromPort': 5000, 'ToPort': 5000, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]},
    ])
    
    security_groups['proxy'] = create_sg(ec2, vpc, "proxy-trusted-host-sg", "Proxy/Trusted Host", [
        {'IpProtocol': 'tcp', 'FromPort': 22, 'ToPort': 22, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]}, 
        {'IpProtocol': 'tcp', 'FromPort': 5000, 'ToPort': 5000, 'IpRanges': [{'CidrIp': vpc_cidr}]},
    ])

    security_groups['mysql'] = create_sg(ec2, vpc, "mysql-cluster-sg", "MySQL Cluster Internal", [
        {'IpProtocol': 'tcp', 'FromPort': 22, 'ToPort': 22, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]},
        {'IpProtocol': 'tcp', 'FromPort': 3306, 'ToPort': 3306, 'IpRanges': [{'CidrIp': vpc_cidr}]},
        {'IpProtocol': 'icmp', 'FromPort': -1, 'ToPort': -1, 'IpRanges': [{'CidrIp': '0.0.0.0/0'}]}
    ])
    
    security_groups['mysql_manager'] = security_groups['mysql']
    security_groups['mysql_worker'] = security_groups['mysql']
    
    return security_groups

def create_sg(ec2, vpc, name, description, ingress_rules):
    try:
        sg = ec2.create_security_group(GroupName=name, Description=description, VpcId=vpc.id)
        sg.authorize_ingress(IpPermissions=ingress_rules)
        return sg.id
    except Exception as e:
        if "InvalidGroup.Duplicate" in str(e):
            return list(vpc.security_groups.filter(GroupNames=[name]))[0].id
        raise e

def read_template(filename):
    path = Path(__file__).parent / "templates" / filename
    if not path.exists():
        path = Path(__file__).parent / filename
    
    if path.exists():
        return path.read_text()
    return f"Template {filename} not found"

def get_mysql_manager_user_data(mysql_password="root123"):
    content = read_template("mysql_manager.sh.tpl")
    return content.replace("{{MYSQL_PASSWORD}}", mysql_password)

def get_mysql_worker_user_data(server_id, mysql_password="root123"):
    content = read_template("mysql_worker.sh.tpl")
    content = content.replace("{{MYSQL_PASSWORD}}", mysql_password)
    return content.replace("{{SERVER_ID}}", str(server_id))

def get_proxy_user_data(manager_ip, worker1_ip, worker2_ip, mysql_password="root123"):
    py_content = read_template("proxy.py.tpl")
    py_content = py_content.replace("{{MYSQL_PASSWORD}}", mysql_password)
    py_content = py_content.replace("{{MANAGER_IP}}", manager_ip)
    py_content = py_content.replace("{{WORKER1_IP}}", worker1_ip)
    py_content = py_content.replace("{{WORKER2_IP}}", worker2_ip)
    
    return f"""#!/bin/bash
exec > /var/log/user-data.log 2>&1
set -x
apt-get update -y && apt-get install -y python3 python3-pip iputils-ping
pip3 install flask pymysql requests
mkdir -p /home/ubuntu/app && cd /home/ubuntu/app
cat > proxy.py <<'EOF'
{py_content}
EOF
nohup python3 proxy.py > proxy.log 2>&1 &
"""

def get_gatekeeper_user_data(proxy_ip):
    py_content = read_template("gatekeeper.py.tpl")
    py_content = py_content.replace("{{PROXY_IP}}", proxy_ip)
    
    return f"""#!/bin/bash
exec > /var/log/user-data.log 2>&1
set -x
apt-get update -y && apt-get install -y python3 python3-pip
pip3 install flask requests
mkdir -p /home/ubuntu/app && cd /home/ubuntu/app
cat > gatekeeper.py <<'EOF'
{py_content}
EOF
nohup python3 gatekeeper.py > gatekeeper.log 2>&1 &
"""

def launch_instance(ec2, sg_id, instance_type, key_name, user_data, name_tag):
    return ec2.create_instances(
        ImageId=UBUNTU_AMI, MinCount=1, MaxCount=1, InstanceType=instance_type,
        SecurityGroupIds=[sg_id], KeyName=key_name, UserData=user_data,
        TagSpecifications=[{'ResourceType': 'instance', 'Tags': [{'Key': 'Name', 'Value': name_tag}]}]
    )[0]

def launch_mysql_cluster(ec2, security_groups, key_name):
    instances = {}
    print("Launching MySQL manager")
    instances['mysql_manager'] = launch_instance(ec2, security_groups['mysql_manager'], 't3.micro', key_name, get_mysql_manager_user_data(), 'MySQL-Manager')
    
    print("Launching workers")
    instances['mysql_worker1'] = launch_instance(ec2, security_groups['mysql_worker'], 't3.micro', key_name, get_mysql_worker_user_data(2), 'MySQL-Worker-1')
    instances['mysql_worker2'] = launch_instance(ec2, security_groups['mysql_worker'], 't3.micro', key_name, get_mysql_worker_user_data(3), 'MySQL-Worker-2')
    return instances

def launch_proxy(ec2, security_groups, key_name, manager_ip, w1_ip, w2_ip):
    print("\nLaunching proxy")
    return launch_instance(ec2, security_groups['proxy'], 't3.small', key_name, get_proxy_user_data(manager_ip, w1_ip, w2_ip), 'Proxy-TrustedHost')

def launch_gatekeeper(ec2, security_groups, key_name, proxy_ip):
    print("\nLaunching gatekeeper")
    return launch_instance(ec2, security_groups['gatekeeper'], 't3.small', key_name, get_gatekeeper_user_data(proxy_ip), 'Gatekeeper')