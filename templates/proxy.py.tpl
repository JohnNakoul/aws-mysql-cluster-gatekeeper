from flask import Flask, request, jsonify
import pymysql
import random
import time
import subprocess
import re

app = Flask(__name__)

MYSQL_PASSWORD = "{{MYSQL_PASSWORD}}"
MANAGER_IP = "{{MANAGER_IP}}"
WORKER_IPS = ["{{WORKER1_IP}}", "{{WORKER2_IP}}"]

ROUTING_MODE = "direct"


def get_db_connection(host, database="sakila"):
    return pymysql.connect(
        host=host,
        user="proxy_user",
        password=MYSQL_PASSWORD,
        database=database,
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10
    )


def is_read_query(query):
    query_upper = query.strip().upper()
    read_patterns = ['SELECT', 'SHOW', 'DESCRIBE', 'DESC', 'EXPLAIN']
    
    for pattern in read_patterns:
        if query_upper.startswith(pattern):
            return True
    return False


def ping_host(host):
    try:
        result = subprocess.run(
            ['ping', '-c', '1', '-W', '1', host],
            capture_output=True,
            text=True,
            timeout=2
        )
        
        if result.returncode == 0:
            match = re.search(r'time=(\d+\.?\d*)', result.stdout)
            if match:
                return float(match.group(1))
        return float('inf')
    except Exception as e:
        print(f"Ping error for {host}: {e}")
        return float('inf')


def select_worker_direct():
    return MANAGER_IP


def select_worker_random():
    return random.choice(WORKER_IPS)


def select_worker_customized():
    best_worker = None
    best_ping = float('inf')
    
    for worker_ip in WORKER_IPS:
        ping_time = ping_host(worker_ip)
        print(f"Ping to {worker_ip}: {ping_time}ms")
        
        if ping_time < best_ping:
            best_ping = ping_time
            best_worker = worker_ip
    
    if best_worker is None:
        best_worker = WORKER_IPS[0]
    
    print(f"Selected worker: {best_worker} (ping: {best_ping}ms)")
    return best_worker


def get_target_host(is_read):
    global ROUTING_MODE
    
    if not is_read:
        print(f"WRITE query -> Manager ({MANAGER_IP})")
        return MANAGER_IP
    
    if ROUTING_MODE == "direct":
        target = select_worker_direct()
        print(f"READ query [DIRECT] -> Manager ({target})")
    elif ROUTING_MODE == "random":
        target = select_worker_random()
        print(f"READ query [RANDOM] -> Worker ({target})")
    elif ROUTING_MODE == "customized":
        target = select_worker_customized()
        print(f"READ query [CUSTOMIZED] -> Worker ({target})")
    else:
        target = MANAGER_IP
        print(f"READ query [DEFAULT] -> Manager ({target})")
    
    return target


def execute_query(query):
    is_read = is_read_query(query)
    target_host = get_target_host(is_read)
    
    start_time = time.time()
    
    try:
        conn = get_db_connection(target_host)
        cursor = conn.cursor()
        cursor.execute(query)
        
        if is_read:
            result = cursor.fetchall()
        else:
            conn.commit()
            result = {"affected_rows": cursor.rowcount}
        
        cursor.close()
        conn.close()
        
        exec_time = time.time() - start_time
        
        return {
            "success": True,
            "target_host": target_host,
            "query_type": "READ" if is_read else "WRITE",
            "routing_mode": ROUTING_MODE,
            "execution_time": exec_time,
            "result": result
        }
        
    except Exception as e:
        return {
            "success": False,
            "target_host": target_host,
            "query_type": "READ" if is_read else "WRITE",
            "routing_mode": ROUTING_MODE,
            "error": str(e)
        }

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({"status": "healthy", "role": "proxy"})


@app.route('/query', methods=['POST'])
def handle_query():
    data = request.get_json()
    
    if not data or 'query' not in data:
        return jsonify({"error": "Missing 'query' in request body"}), 400
    
    query = data['query']
    result = execute_query(query)
    
    return jsonify(result)


@app.route('/mode', methods=['GET'])
def get_mode():
    return jsonify({"routing_mode": ROUTING_MODE})


@app.route('/mode/<new_mode>', methods=['POST'])
def set_mode(new_mode):
    global ROUTING_MODE
    
    valid_modes = ['direct', 'random', 'customized']
    
    if new_mode not in valid_modes:
        return jsonify({
            "error": f"Invalid mode. Valid modes: {valid_modes}"
        }), 400
    
    old_mode = ROUTING_MODE
    ROUTING_MODE = new_mode
    
    return jsonify({
        "message": f"Routing mode changed",
        "old_mode": old_mode,
        "new_mode": ROUTING_MODE
    })


@app.route('/status', methods=['GET'])
def cluster_status():
    status = {
        "manager": {"ip": MANAGER_IP, "status": "unknown"},
        "workers": []
    }
    
    try:
        conn = get_db_connection(MANAGER_IP)
        conn.close()
        status["manager"]["status"] = "online"
    except Exception as e:
        status["manager"]["status"] = f"offline: {str(e)}"
    
    for i, worker_ip in enumerate(WORKER_IPS):
        worker_status = {"ip": worker_ip, "status": "unknown"}
        try:
            conn = get_db_connection(worker_ip)
            conn.close()
            worker_status["status"] = "online"
        except Exception as e:
            worker_status["status"] = f"offline: {str(e)}"
        status["workers"].append(worker_status)
    
    return jsonify(status)


@app.route('/ping-test', methods=['GET'])
def ping_test():
    results = {}
    
    results["manager"] = {
        "ip": MANAGER_IP,
        "ping_ms": ping_host(MANAGER_IP)
    }
    
    for i, worker_ip in enumerate(WORKER_IPS):
        results[f"worker_{i+1}"] = {
            "ip": worker_ip,
            "ping_ms": ping_host(worker_ip)
        }
    
    return jsonify(results)


if __name__ == '__main__':
    print(f"Starting Proxy Server...")
    print(f"Manager: {MANAGER_IP}")
    print(f"Workers: {WORKER_IPS}")
    print(f"Initial Routing Mode: {ROUTING_MODE}")
    
    app.run(host='0.0.0.0', port=5000, debug=False)