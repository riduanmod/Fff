# ------------------------------------------------------------
# Free Fire Account Info API — Credit: @SENKU_CODEX
# JOIN    : @SENKU_CODEX  FOR MORE SRC | API | BOT CODE | METHOD
# Purpose : Fetch Free Fire profile details using UID (Direct Auth)
# ------------------------------------------------------------

import time
import threading
import requests
from flask import Flask, jsonify, request
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from google.protobuf.json_format import MessageToDict, ParseDict

# --- Local Config & Game Version ---
from config import Config

# --- Protobuf Imports ---
from data_pb2 import AccountPersonalShowInfo
import uid_generator_pb2
from Pb2 import FreeFire_pb2  # টোকেন জেনারেট করার জন্য (LoginReq/LoginRes)

app = Flask(__name__)
# এটি নিশ্চিত করবে যেন ব্রাউজারে JSON রেসপন্সের সিরিয়াল উল্টাপাল্টা না হয়
app.json.sort_keys = False

# Cache memory for storing tokens and server URLs dynamically
cached_tokens = {}
jwt_lock = threading.Lock()

# ---------------- AES ENCRYPTION ----------------
def encrypt_aes_bytes(data_bytes, key, iv):
    """Encrypt payload directly using bytes."""
    cipher = AES.new(key, AES.MODE_CBC, iv)
    padded_data = pad(data_bytes, AES.block_size)
    return cipher.encrypt(padded_data)

# ---------------- TOKEN GENERATION (DIRECT AUTH) ----------------
def get_access_token(account_data):
    """1. Get Access Token from Garena OAuth."""
    url = "https://ffmconnect.live.gop.garenanow.com/oauth/guest/token/grant"
    payload = f"{account_data}&response_type=token&client_type=2&client_secret=2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3&client_id=100067"
    headers = {
        'User-Agent': Config.USER_AGENT, 
        'Connection': "Keep-Alive", 
        'Content-Type': "application/x-www-form-urlencoded"
    }
    resp = requests.post(url, data=payload, headers=headers, timeout=10)
    data = resp.json()
    return data.get("access_token", "0"), data.get("open_id", "0")

def generate_jwt_directly(region):
    """2. Perform MajorLogin to get JWT and Server URL."""
    account = Config.get_account(region)
    try:
        # Get Auth tokens
        token_val, open_id = get_access_token(account)
        
        # Prepare LoginReq Protobuf
        body = {
            "open_id": open_id, 
            "open_id_type": "4", 
            "login_token": token_val, 
            "orign_platform_type": "4"
        }
        req_msg = FreeFire_pb2.LoginReq()
        ParseDict(body, req_msg)
        proto_bytes = req_msg.SerializeToString()
        
        # Encrypt Payload
        payload = encrypt_aes_bytes(proto_bytes, Config.MAIN_KEY, Config.MAIN_IV)
        
        # Request MajorLogin
        url = "https://loginbp.ggblueshark.com/MajorLogin"
        headers = {
            'User-Agent': Config.USER_AGENT, 
            'Connection': "Keep-Alive", 
            'Content-Type': "application/octet-stream", 
            'Expect': "100-continue",
            'X-Unity-Version': Config.UNITY_VERSION, 
            'X-GA': "v1 1", 
            'ReleaseVersion': Config.RELEASE_VERSION
        }
        
        resp = requests.post(url, data=payload, headers=headers, timeout=15)
        if resp.status_code == 200:
            res_msg = FreeFire_pb2.LoginRes()
            res_msg.ParseFromString(resp.content)
            msg_dict = MessageToDict(res_msg)
            
            # Store in Cache safely
            with jwt_lock:
                cached_tokens[region] = {
                    'token': msg_dict.get('token', '0'),
                    'server_url': msg_dict.get('serverUrl', '0'),
                    'expires_at': time.time() + 25200  # Token valid for 7 hours
                }
            print(f"[JWT] Token generated successfully for region: {region}")
            return cached_tokens[region]
        else:
            print(f"[JWT] MajorLogin failed with status: {resp.status_code}")
            
    except Exception as e:
        print(f"[JWT] Error generating token for {region}: {e}")
    return None

def ensure_jwt_token(region):
    """Return valid token from cache or generate a new one."""
    with jwt_lock:
        info = cached_tokens.get(region)
        if info and time.time() < info['expires_at']:
            return info
    return generate_jwt_directly(region)

def jwt_token_updater():
    """Background thread to refresh all tokens automatically."""
    while True:
        time.sleep(25000)  # Refresh slightly before expiration
        for region in Config.SUPPORTED_REGIONS:
            generate_jwt_directly(region)

# ---------------- API REQUEST (PLAYER INFO) ----------------
def fetch_player_info(uid, region):
    """Fetch user profile information directly using generated JWT."""
    token_info = ensure_jwt_token(region)
    if not token_info:
        raise Exception(f"Failed to generate JWT token for region {region}")
    
    token = token_info['token']
    server_url = token_info['server_url']
    endpoint = f"{server_url}/GetPlayerPersonalShow"
    
    # Generate Protobuf for Request
    message = uid_generator_pb2.uid_generator()
    message.saturn_ = int(uid)
    message.garena = 1
    protobuf_data = message.SerializeToString()
    
    # Encrypt Data
    encrypted_payload = encrypt_aes_bytes(protobuf_data, Config.MAIN_KEY, Config.MAIN_IV)
    
    headers = {
        'User-Agent': Config.USER_AGENT,
        'Connection': 'Keep-Alive',
        'Expect': '100-continue',
        'Authorization': f"Bearer {token}",
        'X-Unity-Version': Config.UNITY_VERSION,
        'X-GA': 'v1 1',
        'ReleaseVersion': Config.RELEASE_VERSION,
        'Content-Type': 'application/octet-stream',
    }
    
    response = requests.post(endpoint, headers=headers, data=encrypted_payload, timeout=15)
    response.raise_for_status()
    
    # Parse Response using data_pb2
    response_message = AccountPersonalShowInfo()
    response_message.ParseFromString(response.content)
    return MessageToDict(response_message)

# ---------------- FLASK ROUTES ----------------
@app.route('/info', methods=['GET'])
def get_player_info():
    try:
        uid = request.args.get('uid')
        region = request.args.get('region', 'IND').upper()
        
        if not uid:
            return jsonify({"error": "UID parameter is required"}), 400
        
        # Check Region
        if region not in Config.SUPPORTED_REGIONS:
            region = "DEFAULT"
        
        # Fetch Info
        result = fetch_player_info(uid, region)
        
        # Branding
        result['Owners'] = ['SENKU CODEX']
        result['API_Method'] = 'Direct Garena Auth'
        return jsonify(result)
        
    except ValueError:
        return jsonify({"error": "Invalid UID format"}), 400
    except Exception as e:
        print(f"[ERROR] Processing request: {e}")
        return jsonify({"error": f"Failure to process the data: {str(e)}"}), 500

@app.route('/')
def index():
    return jsonify({
        "message": "Free Fire Account Info API - SENKU CODEX",
        "endpoint": "/info?uid=PLAYER_UID&region=REGION",
        "status": "Direct Auth Active",
        "supported_regions": list(Config.SUPPORTED_REGIONS)
    })

# ---------------- MAIN ----------------
if __name__ == "__main__":
    # Pre-fetch token for default regions smoothly
    threading.Thread(target=generate_jwt_directly, args=("IND",), daemon=True).start()
    
    # Start auto token refreshing thread
    threading.Thread(target=jwt_token_updater, daemon=True).start()
    
    # Run the server
    app.run(host="0.0.0.0", port=Config.PORT, debug=Config.DEBUG)
        
