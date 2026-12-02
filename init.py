import subprocess
import sys
import os


def install_requirements(file_name='requirements.txt'):
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, file_name)

    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", file_path])
        print(f"Successfully installed packages from {file_path}\n")
    except subprocess.CalledProcessError as e:
        print(f"Error occurred while installing packages: {e}")


def get_aws_credentials(file_name='aws_credentials.txt'):
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, file_name)

    credentials = {}
    with open(file_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line.startswith('aws_access_key_id'):
                credentials['aws_access_key_id'] = line.split('=', 1)[1].strip()
            elif line.startswith('aws_secret_access_key'):
                credentials['aws_secret_access_key'] = line.split('=', 1)[1].strip()
            elif line.startswith('aws_session_token'):
                credentials['aws_session_token'] = line.split('=', 1)[1].strip()

    return credentials


def create_session(aws_credentials):
    import boto3

    session_kwargs = {
        "aws_access_key_id": aws_credentials["aws_access_key_id"],
        "aws_secret_access_key": aws_credentials["aws_secret_access_key"],
        "region_name": "us-east-1",
    }

    if "aws_session_token" in aws_credentials:
        session_kwargs["aws_session_token"] = aws_credentials["aws_session_token"]

    session = boto3.Session(**session_kwargs)
    ec2 = session.resource("ec2")
    ec2_client = session.client("ec2")

    return session, ec2, ec2_client
