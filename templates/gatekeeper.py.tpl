from flask import Flask, request, jsonify
import requests
import re
import hashlib
import time

app = Flask(__name__)

PROXY_IP = "{{PROXY_IP}}"
PROXY_PORT = 5000

API_KEYS = {
    "admin_key_123": {"user": "admin", "role": "admin"},
    "user_key_456": {"user": "benchmark_user", "role": "user"},
    "test_key_789": {"user": "test_user", "role": "user"}
}

REQUEST_LOG = []


def validate_api_key(api_key):
    if api_key in API_KEYS:
        return True, API_KEYS[api_key]
    return False, None


def is_dangerous_query(query):

    query_upper = query.strip().upper()
    
    dangerous_patterns = [
        (r'\bDROP\s+TABLE\b', "DROP TABLE not allowed"),
        (r'\bDROP\s+DATABASE\b', "DROP DATABASE not allowed"),
        (r'\bTRUNCATE\s+TABLE\b', "TRUNCATE TABLE not allowed"),
        (r'\bDELETE\s+FROM\s+\w+\s*;?\s*$', "DELETE without WHERE not allowed"),
        (r'\bDELETE\s+FROM\s+\w+\s+WHERE\s+1\s*=\s*1', "DELETE ALL not allowed"),
        (r'\bUPDATE\s+\w+\s+SET\s+.*WHERE\s+1\s*=\s*1', "UPDATE ALL not allowed"),
        (r'\bGRANT\b', "GRANT not allowed"),
        (r'\bREVOKE\b', "REVOKE not allowed"),
        (r'\bCREATE\s+USER\b', "CREATE USER not allowed"),
        (r'\bDROP\s+USER\b', "DROP USER not allowed"),
        (r'\bALTER\s+USER\b', "ALTER USER not allowed"),
        (r';\s*--', "SQL comment injection not allowed"),
        (r'\bUNION\s+SELECT\b', "UNION injection not allowed"),
        (r'\bINTO\s+OUTFILE\b', "File write not allowed"),
        (r'\bLOAD_FILE\b', "File read not allowed"),
        (r'\bSHUTDOWN\b', "SHUTDOWN not allowed"),
    ]
    
    for pattern, reason in dangerous_patterns:
        if re.search(pattern, query_upper):
            return True, reason
    
    return False, None


def sanitize_query(query):
    query = re.sub(r'\s+', ' ', query.strip())
    query = re.sub(r'/\*.*?\*/', '', query)
    query = re.sub(r'--.*$', '', query, flags=re.MULTILINE)
    
    return query.strip()


def log_request(api_key, query, status, response_time):
    user_info = API_KEYS.get(api_key, {"user": "unknown"})
    
    log_entry = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user": user_info.get("user", "unknown"),
        "query_hash": hashlib.md5(query.encode()).hexdigest()[:8],
        "query_preview": query[:50] + "..." if len(query) > 50 else query,
        "status": status,
        "response_time_ms": round(response_time * 1000, 2)
    }
    
    REQUEST_LOG.append(log_entry)
    
    if len(REQUEST_LOG) > 1000:
        REQUEST_LOG.pop(0)
    
    print(f"[{log_entry['timestamp']}] {log_entry['user']}: {log_entry['status']} ({log_entry['response_time_ms']}ms)")


def forward_to_proxy(endpoint, method="GET", data=None):
    url = f"http://{PROXY_IP}:{PROXY_PORT}{endpoint}"
    try:
        if method == "GET":
            response = requests.get(url, timeout=30)
        elif method == "POST":
            response = requests.post(url, json=data, timeout=30)
        else:
            return None, "Invalid method"
        
        return response.json(), None
        
    except requests.exceptions.ConnectionError:
        return None, "Cannot connect to Trusted Host"
    except requests.exceptions.Timeout:
        return None, "Request to Trusted Host timed out"
    except Exception as e:
        return None, f"Error communicating with Trusted Host: {str(e)}"

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({
        "status": "healthy",
        "role": "gatekeeper",
        "proxy_ip": PROXY_IP
    })

@app.route('/query', methods=['POST'])
def handle_query():
    start_time = time.time()
    
    api_key = request.headers.get('X-API-Key')
    
    if not api_key:
        return jsonify({
            "error": "Missing API key",
            "hint": "Include 'X-API-Key' header"
        }), 401
    
    is_valid, user_info = validate_api_key(api_key)
    
    if not is_valid:
        return jsonify({"error": "Invalid API key"}), 403
    
    data = request.get_json()
    
    if not data or 'query' not in data:
        log_request(api_key, "", "INVALID_REQUEST", time.time() - start_time)
        return jsonify({"error": "Missing 'query' in request body"}), 400
    
    query = data['query']
    
    query = sanitize_query(query)
    
    if not query:
        log_request(api_key, "", "EMPTY_QUERY", time.time() - start_time)
        return jsonify({"error": "Empty query after sanitization"}), 400
    
    is_dangerous, reason = is_dangerous_query(query)
    
    if is_dangerous:
        log_request(api_key, query, f"BLOCKED: {reason}", time.time() - start_time)
        return jsonify({
            "error": "Query blocked by security policy",
            "reason": reason
        }), 403
    
    result, error = forward_to_proxy('/query', method="POST", data={"query": query})
    
    if error:
        log_request(api_key, query, f"PROXY_ERROR: {error}", time.time() - start_time)
        return jsonify({"error": error}), 502
    
    log_request(api_key, query, "SUCCESS", time.time() - start_time)
    
    result["authenticated_user"] = user_info["user"]
    return jsonify(result)


@app.route('/mode', methods=['GET'])
def get_mode():
    api_key = request.headers.get('X-API-Key')
    
    if not api_key or not validate_api_key(api_key)[0]:
        return jsonify({"error": "Authentication required"}), 401
    
    result, error = forward_to_proxy('/mode', method="GET")
    
    if error:
        return jsonify({"error": error}), 502
    
    return jsonify(result)


@app.route('/mode/<new_mode>', methods=['POST'])
def set_mode(new_mode):
    api_key = request.headers.get('X-API-Key')
    
    if not api_key:
        return jsonify({"error": "Authentication required"}), 401
    
    is_valid, user_info = validate_api_key(api_key)
    
    if not is_valid:
        return jsonify({"error": "Invalid API key"}), 403
    
    if user_info.get("role") != "admin":
        return jsonify({"error": "Admin access required"}), 403
    
    result, error = forward_to_proxy(f'/mode/{new_mode}', method="POST")
    
    if error:
        return jsonify({"error": error}), 502
    
    return jsonify(result)


@app.route('/status', methods=['GET'])
def cluster_status():
    api_key = request.headers.get('X-API-Key')
    
    if not api_key or not validate_api_key(api_key)[0]:
        return jsonify({"error": "Authentication required"}), 401
    
    result, error = forward_to_proxy('/status', method="GET")
    
    if error:
        return jsonify({"error": error}), 502
    
    return jsonify(result)


@app.route('/logs', methods=['GET'])
def get_logs():
    api_key = request.headers.get('X-API-Key')
    
    if not api_key:
        return jsonify({"error": "Authentication required"}), 401
    
    is_valid, user_info = validate_api_key(api_key)
    
    if not is_valid:
        return jsonify({"error": "Invalid API key"}), 403
    
    if user_info.get("role") != "admin":
        return jsonify({"error": "Admin access required"}), 403
    
    return jsonify({
        "total_requests": len(REQUEST_LOG),
        "recent_logs": REQUEST_LOG[-100:]
    })


@app.route('/validate', methods=['POST'])
def validate_query():
    api_key = request.headers.get('X-API-Key')
    
    if not api_key or not validate_api_key(api_key)[0]:
        return jsonify({"error": "Authentication required"}), 401
    
    data = request.get_json()
    
    if not data or 'query' not in data:
        return jsonify({"error": "Missing 'query' in request body"}), 400
    
    query = sanitize_query(data['query'])
    is_dangerous, reason = is_dangerous_query(query)
    
    return jsonify({
        "query": query,
        "is_valid": not is_dangerous,
        "blocked": is_dangerous,
        "reason": reason if is_dangerous else "Query passed validation"
    })


if __name__ == '__main__':
    print(f"Starting Gatekeeper Server...")
    print(f"Trusted Host (Proxy): {PROXY_IP}:{PROXY_PORT}")
    print(f"Registered API keys: {len(API_KEYS)}")
    
    app.run(host='0.0.0.0', port=5000, debug=False)