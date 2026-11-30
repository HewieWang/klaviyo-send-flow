import streamlit as st
import requests
import uuid
import json
from datetime import datetime

st.set_page_config(page_title="Klaviyo Flow 触发器", layout="wide")

# ============================================================
# 1. API 凭证（优先从 st.secrets 读取，否则手动输入）
# ============================================================
def get_api_key():
    try:
        return st.secrets["KLAVIYO_PRIVATE_API_KEY"]
    except (KeyError, FileNotFoundError):
        return st.sidebar.text_input(
            "Klaviyo Private API Key",
            type="password",
            help="Settings → API Keys → Create Private API Key",
        )

API_KEY = get_api_key()
if not API_KEY:
    st.info("请在侧边栏输入 Klaviyo Private API Key，或在 .streamlit/secrets.toml 中配置 KLAVIYO_PRIVATE_API_KEY")
    st.stop()

# Klaviyo 要求所有请求携带 revision 头，建议使用当前稳定版本
API_REVISION = st.sidebar.text_input("API Revision", value="2026-10-15")
BASE_URL = "https://a.klaviyo.com/api"

HEADERS = {
    "Authorization": f"Klaviyo-API-Key {API_KEY}",
    "Content-Type": "application/json",
    "revision": API_REVISION,
    "Accept": "application/json",
}


# ============================================================
# 2. 通用请求封装
# ============================================================
def klaviyo_post(path: str, payload: dict):
    url = f"{BASE_URL}{path}"
    try:
        resp = requests.post(url, headers=HEADERS, json=payload, timeout=30)
        if resp.status_code in (200, 201, 202):
            try:
                return True, resp.json()
            except Exception:
                return True, {"raw_text": resp.text}
        else:
            try:
                err = resp.json()
            except Exception:
                err = resp.text
            return False, {"status_code": resp.status_code, "error": err}
    except requests.exceptions.RequestException as e:
        return False, {"status_code": None, "error": str(e)}


# ============================================================
# 3. 触发方式一：直接触发 Flow
#    端点：POST /flows/{flow_id}/trigger/
# ============================================================
def trigger_flow_direct(flow_id: str, profiles: list):
    path = f"/flows/{flow_id}/trigger/"
    payload = {"profiles": profiles}
    return klaviyo_post(path, payload)


# ============================================================
# 4. 触发方式二：创建事件（Metric 型 Flow 的触发器）
#    端点：POST /events/
# ============================================================
def create_event_trigger(
    metric_name: str,
    profile_identifier: dict,   # {"email": "..."} 或 {"id": "..."} 或 {"phone_number": "..."}
    properties: dict | None = None,
    value: float | None = None,
    unique_id: str | None = None,
    event_time: str | None = None,
):
    if unique_id is None:
        unique_id = str(uuid.uuid4())

    attributes = {
        "properties": properties or {},
        "metric": {
            "data": {
                "type": "metric",
                "attributes": {"name": metric_name},
            }
        },
        "profile": {
            "data": {
                "type": "profile",
                "attributes": profile_identifier,
            }
        },
        "unique_id": unique_id,
    }

    if value is not None:
        attributes["value"] = value
    if event_time:
        attributes["time"] = event_time

    payload = {
        "data": {
            "type": "event",
            "attributes": attributes,
        }
    }
    return klaviyo_post("/events/", payload)


# ============================================================
# 5. 页面 UI
# ============================================================
st.title("📨 Klaviyo Flow 自动触发器")
st.caption("Flow 需在 Klaviyo 后台预先建好并发布为 Live，本工具只负责通过 API 触发。")

trigger_mode = st.radio(
    "选择触发器类型",
    options=["direct_flow", "custom_event"],
    format_func=lambda x: "直接触发 Flow（按 Flow ID）" if x == "direct_flow" else "创建事件（触发 Metric 型 Flow）",
    horizontal=True,
)

st.divider()

# ---------- 方式一：直接触发 Flow ----------
if trigger_mode == "direct_flow":
    st.subheader("直接触发 Flow")
    st.caption("对应 Klaviyo API：POST /flows/{flow_id}/trigger/")

    flow_id = st.text_input(
        "Flow ID",
        help="在 Klaviyo 后台打开目标 Flow，URL 中 /flows/ 后面的字符串即为 Flow ID",
    )

    st.markdown("**目标 Profile**")
    profile_input_mode = st.radio(
        "Profile 标识方式",
        ["email", "id", "phone_number"],
        horizontal=True,
        label_visibility="collapsed",
    )
    profile_value = st.text_input(
        f"Profile {profile_input_mode}",
        placeholder={"email": "user@example.com", "id": "01GDD...", "phone_number": "+86138..."}[profile_input_mode],
    )

    profiles = [{profile_input_mode: profile_value.strip()}] if profile_value.strip() else []

    if st.button("🚀 触发 Flow", type="primary", disabled=not (flow_id.strip() and profiles)):
        with st.spinner("正在触发..."):
            ok, result = trigger_flow_direct(flow_id.strip(), profiles)
        if ok:
            st.success("Flow 触发请求已发送")
        else:
            st.error(f"触发失败（HTTP {result.get('status_code')}）")
        with st.expander("查看响应详情"):
            st.json(result)

# ---------- 方式二：创建事件 ----------
else:
    st.subheader("创建事件触发 Metric 型 Flow")
    st.caption("对应 Klaviyo API：POST /events/  ·  Klaviyo 收到事件后，匹配 Metric 名称的 Live Flow 会被自动触发")

    metric_name = st.text_input(
        "Metric / 事件名称",
        placeholder="例如：Reset Password、Order Shipped、Custom Automation",
        help="Flow 的触发条件中设置的 Metric 名称必须与此完全一致",
    )

    st.markdown("**目标 Profile**")
    profile_identifier_type = st.selectbox(
        "Profile 标识字段",
        ["email", "id", "phone_number"],
        index=0,
    )
    profile_identifier_value = st.text_input(
        f"Profile {profile_identifier_type}",
        placeholder="user@example.com",
    )

    st.markdown("**事件属性（可选，JSON 格式）**")
    props_raw = st.text_area(
        "properties",
        value='{\n  "reset_link": "https://example.com/reset?token=abc",\n  "user_name": "Jane"\n}',
        height=120,
        help="事件属性可用于 Flow 中的个性化变量、条件分支，也可用于后续分群",
    )

    col1, col2 = st.columns(2)
    with col1:
        event_value = st.number_input("Value（可选）", value=0.0, step=0.01, format="%.2f")
        event_value = None if event_value == 0.0 else event_value
    with col2:
        unique_id = st.text_input("unique_id（留空自动生成 UUID v4）", value="")

    use_custom_time = st.checkbox("使用自定义事件时间", value=False)
    event_time = None
    if use_custom_time:
        event_time = st.text_input(
            "事件时间（ISO 8601）",
            value=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    # 解析 properties
    properties = {}
    props_valid = True
    if props_raw.strip():
        try:
            properties = json.loads(props_raw)
            if not isinstance(properties, dict):
                st.warning("properties 必须是 JSON 对象（{...}），当前不是对象，将忽略。")
                properties = {}
        except json.JSONDecodeError as e:
            st.error(f"properties JSON 格式错误：{e}")
            props_valid = False

    if st.button("📤 创建事件并触发", type="primary", disabled=not (metric_name.strip() and profile_identifier_value.strip() and props_valid)):
        profile_identifier = {profile_identifier_type: profile_identifier_value.strip()}
        with st.spinner("正在创建事件..."):
            ok, result = create_event_trigger(
                metric_name=metric_name.strip(),
                profile_identifier=profile_identifier,
                properties=properties,
                value=event_value,
                unique_id=unique_id.strip() or None,
                event_time=event_time,
            )
        if ok:
            st.success("事件已创建，匹配的 Live Flow 将自动触发")
        else:
            st.error(f"创建事件失败（HTTP {result.get('status_code')}）")
        with st.expander("查看响应详情"):
            st.json(result)


# ============================================================
# 6. 侧边栏：当前配置摘要（不暴露完整 Key）
# ============================================================
with st.sidebar:
    st.divider()
    st.caption("当前配置")
    st.code(
        f"API Revision: {API_REVISION}\n"
        f"Trigger Mode: {trigger_mode}",
        language="text",
    )
    if API_KEY:
        masked = API_KEY[:4] + "****" + API_KEY[-2:] if len(API_KEY) > 6 else "****"
        st.caption(f"API Key: {masked}")
