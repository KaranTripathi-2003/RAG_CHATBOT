import os
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
API_URL = os.getenv("API_URL", "http://localhost:8000")

st.set_page_config(page_title="Ask My Notes", page_icon="📚", layout="wide")

def api_call(endpoint, method="GET", **kwargs):
    headers = {}
    if "token" in st.session_state:
        headers["Authorization"] = f"Bearer {st.session_state.token}"
    
    url = f"{API_URL}{endpoint}"
    if method == "GET":
        r = requests.get(url, headers=headers, **kwargs)
    elif method == "POST":
        r = requests.post(url, headers=headers, **kwargs)
    elif method == "DELETE":
        r = requests.delete(url, headers=headers, **kwargs)
    
    r.raise_for_status()
    return r.json()

if "token" not in st.session_state:
    st.title("🔐 Login / Sign Up")
    
    tab1, tab2 = st.tabs(["Login", "Sign Up"])
    
    with tab1:
        with st.form("login"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submit = st.form_submit_button("Login")
            
            if submit:
                try:
                    result = requests.post(
                        f"{API_URL}/auth/login",
                        json={"username": username, "password": password}
                    ).json()
                    st.session_state.token = result["access_token"]
                    st.success("Logged in!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Login failed: {e}")
    
    with tab2:
        with st.form("signup"):
            new_user = st.text_input("Username")
            new_email = st.text_input("Email")
            new_pass = st.text_input("Password", type="password")
            signup_btn = st.form_submit_button("Sign Up")
            
            if signup_btn:
                try:
                    result = requests.post(
                        f"{API_URL}/auth/signup",
                        json={"username": new_user, "email": new_email, "password": new_pass}
                    ).json()
                    st.session_state.token = result["access_token"]
                    st.success("Account created!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Signup failed: {e}")
    
    st.stop()

with st.sidebar:
    user_info = api_call("/auth/me")
    st.markdown(f"👤 **{user_info['username']}**")
    
    if st.button("🚪 Logout"):
        del st.session_state.token
        st.rerun()
    
    st.divider()
    st.markdown("💬 **Your Chats**")
    sessions = api_call("/sessions")
    
    if st.button(" New Chat"):
        new = api_call("/sessions/create", method="POST")
        st.session_state.current_session = new["session_id"]
        st.rerun()
    
    for sess in sessions:
        col1, col2 = st.columns([4, 1])
        with col1:
            if st.button(f"📝 {sess['title'][:30]}", key=sess["session_id"]):
                st.session_state.current_session = sess["session_id"]
                st.rerun()
        with col2:
            if st.button("🗑️", key=f"del_{sess['session_id']}"):
                api_call(f"/sessions/{sess['session_id']}", method="DELETE")
                st.rerun()

if "current_session" not in st.session_state and sessions:
    st.session_state.current_session = sessions[0]["session_id"]

tab1, tab2 = st.tabs(["💬 Chat", "📁 Upload"])

with tab1:
    if "current_session" not in st.session_state:
        st.info("Create a new chat to get started")
    else:
        messages = api_call(f"/sessions/{st.session_state.current_session}/messages")
        
        for msg in messages:
            with st.chat_message(msg["role"]):
                st.write(msg["content"])
        
        if question := st.chat_input("Ask anything..."):
            with st.chat_message("user"):
                st.write(question)
            
            with st.spinner("Thinking..."):
                try:
                    result = api_call(
                        "/query",
                        method="POST",
                        json={
                            "question": question,
                            "session_id": st.session_state.current_session
                        }
                    )
                    with st.chat_message("assistant"):
                        st.write(result["answer"])
                    st.rerun()
                except Exception as e:
                    st.error(f"Error: {e}")

with tab2:
    st.subheader("📁 Upload Documents")
    
    uploaded = st.file_uploader("Supported: PDF, DOCX, TXT, CSV", type=["pdf", "docx", "txt", "csv"])
    
    if uploaded and st.button("🚀 Index"):
        with st.spinner("Processing..."):
            try:
                result = api_call("/ingest", method="POST", files={"file": (uploaded.name, uploaded.read())})
                st.success(f"✅ {result['message']} — {result['chunks']} chunks")
            except Exception as e:
                st.error(f"❌ {e}")
    
    st.divider()
    st.subheader("🌐 Index from URL")
    url = st.text_input("Enter webpage URL")
    if url and st.button("📥 Scrape & Index"):
        with st.spinner("Fetching..."):
            try:
                result = api_call("/ingest/url", method="POST", json={"url": url})
                st.success(f"✅ {result['message']}")
            except Exception as e:
                st.error(f"❌ {e}")