import streamlit as st
import requests
import uuid
import json
from datetime import datetime

st.set_page_config(page_title="Klaviyo Flow 触发器", layout="wide")


# ============================================================
# 1. API 凭证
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
# 3. 触发器函数
# ============================================================
def trigger_flow_direct(flow_id: str, profiles: list):
    """批量直接触发 Flow（一次请求，profiles 数组）"""
    path = f"/flows/{flow_id}/trigger/"
    payload = {"profiles": profiles}
    return klaviyo_post(path, payload)


def create_event_trigger(
    metric_name: str,
    profile_identifier: dict,
    properties: dict | None = None,
    value: float | None = None,
    unique_id: str | None = None,
    event_time: str | None = None,
):
    """单条事件（每个事件仅对应一个 profile）"""
    if unique_id is None:
        unique_id = str(uuid.uuid4())

    attributes = {
        "properties": properties or {},
        "metric": {
            "data": {"type": "metric", "attributes": {"name": metric_name}}
        },
        "profile": {
            "data": {"type": "profile", "attributes": profile_identifier}
        },
        "unique_id": unique_id,
    }
    if value is not None:
        attributes["value"] = value
    if event_time:
        attributes["time"] = event_time

    return klaviyo_post("/events/", {"data": {"type": "event", "attributes": attributes}})


# ============================================================
# 4. 工具函数：解析多行标识（去空行、去重）
# ============================================================
def parse_identifiers(raw: str) -> list[str]:
    seen, result = set(), []
    for line in raw.splitlines():
        v = line.strip()
        if v and v not in seen:
            seen.add(v)
            result.append(v)
    return result


# ============================================================
# 5. 页面 UI
# ============================================================
st.title("📨 Klaviyo Flow 自动触发器")
st.caption("Flow 需在 Klaviyo 后台预先建好并发布为 Live，本工具只负责通过 API 触发。")

trigger_mode = st.radio(
    "选择触发器类型",
    options=["direct_flow", "custom_event"],
    index=1,  # 默认选中「创建事件」
    format_func=lambda x: "直接触发 Flow（按 Flow ID）"
    if x == "direct_flow"
    else "创建事件（触发 Metric 型 Flow）",
    horizontal=True,
)

st.divider()


# ---------- 方式一：直接触发 Flow ----------
if trigger_mode == "direct_flow":
    st.subheader("直接触发 Flow")
    st.caption("对应 Klaviyo API：POST /flows/{flow_id}/trigger/  ·  支持批量 Profile，一次请求发送")

    flow_id = st.text_input(
        "Flow ID",
        help="在 Klaviyo 后台打开目标 Flow，URL 中 /flows/ 后面的字符串即为 Flow ID",
    )

    st.markdown("**目标 Profile（每行一个，支持批量）**")
    profile_type = st.radio(
        "Profile 标识方式",
        ["email", "id", "phone_number"],
        horizontal=True,
        label_visibility="collapsed",
    )
    profile_raw = st.text_area(
        f"Profile {profile_type}（每行一个）",
        height=140,
        placeholder={
            "email": "user1@example.com\nuser2@example.com",
            "id": "01GDD...\n01GDE...",
            "phone_number": "+8613800000001\n+8613800000002",
        }[profile_type],
        label_visibility="collapsed",
    )
    identifiers = parse_identifiers(profile_raw)
    if identifiers:
        st.caption(f"已识别 {len(identifiers)} 个有效标识")

    if st.button(
        "🚀 触发 Flow",
        type="primary",
        disabled=not (flow_id.strip() and identifiers),
    ):
        profiles = [{profile_type: v} for v in identifiers]
        with st.spinner(f"正在触发 {len(profiles)} 个 Profile 的 Flow..."):
            ok, result = trigger_flow_direct(flow_id.strip(), profiles)
        if ok:
            st.success(f"已向 Klaviyo 提交 {len(profiles)} 个 Profile 的触发请求")
        else:
            st.error(f"触发失败（HTTP {result.get('status_code')}）")
        with st.expander("查看响应详情"):
            st.json(result)


# ---------- 方式二：创建事件 ----------
else:
    st.subheader("创建事件触发 Metric 型 Flow")
    st.caption(
        "对应 Klaviyo API：POST /events/  ·  Klaviyo 收到事件后，匹配 Metric 名称的 Live Flow 会被自动触发。"
        "批量邮箱将逐个创建事件。"
    )

    metric_name = st.text_input(
        "Metric / 事件名称",
        placeholder="例如：Reset Password、Order Shipped、Custom Automation",
        help="Flow 的触发条件中设置的 Metric 名称必须与此完全一致",
    )

    st.markdown("**目标 Profile（每行一个，支持批量邮箱）**")
    profile_type = st.selectbox(
        "Profile 标识字段", ["email", "id", "phone_number"], index=0
    )
    profile_raw = st.text_area(
        f"Profile {profile_type}（每行一个）",
        height=140,
        placeholder={
            "email": "user1@example.com\nuser2@example.com\nuser3@example.com",
            "id": "01GDD...\n01GDE...",
            "phone_number": "+8613800000001\n+8613800000002",
        }[profile_type],
        label_visibility="collapsed",
    )
    identifiers = parse_identifiers(profile_raw)
    if identifiers:
        st.caption(f"已识别 {len(identifiers)} 个有效标识")

    st.markdown("**事件属性（可选，JSON 格式）**")
    props_raw = st.text_area(
        "properties",
        value='{\n  "prize": "1"\n}',
        height=120,
        label_visibility="collapsed",
        help="事件属性可用于 Flow 中的个性化变量、条件分支，也可用于后续分群",
    )

    col1, col2 = st.columns(2)
    with col1:
        event_value = st.number_input("Value（可选）", value=0.0, step=0.01, format="%.2f")
        event_value = None if event_value == 0.0 else event_value
    with col2:
        unique_id = st.text_input(
            "unique_id 前缀（留空则为每个 profile 自动生成 UUID v4）",
            value="",
            help="如果填写，会拼接序号后缀（如 abc-1, abc-2）以保证批量发送时的幂等性",
        )

    use_custom_time = st.checkbox("使用自定义事件时间", value=False)
    event_time = None
    if use_custom_time:
        event_time = st.text_input(
            "事件时间（ISO 8601）",
            value=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    # 解析 properties
    properties, props_valid = {}, True
    if props_raw.strip():
        try:
            properties = json.loads(props_raw)
            if not isinstance(properties, dict):
                st.warning("properties 必须是 JSON 对象（{...}），当前不是对象，将忽略。")
                properties = {}
        except json.JSONDecodeError as e:
            st.error(f"properties JSON 格式错误：{e}")
            props_valid = False

    if st.button(
        "📤 创建事件并触发",
        type="primary",
        disabled=not (metric_name.strip() and identifiers and props_valid),
    ):
        progress = st.progress(0.0, text="开始创建事件...")
        results = []
        for i, ident in enumerate(identifiers):
            uid = f"{unique_id.strip()}-{i + 1}" if unique_id.strip() else None
            ok, result = create_event_trigger(
                metric_name=metric_name.strip(),
                profile_identifier={profile_type: ident},
                properties=properties,
                value=event_value,
                unique_id=uid,
                event_time=event_time,
            )
            if ok:
                detail = "已创建"
            else:
                detail = f"HTTP {result.get('status_code')} | {str(result.get('error'))[:120]}"
            results.append(
                {
                    "Profile": ident,
                    "状态": "✅ 成功" if ok else "❌ 失败",
                    "详情": detail,
                }
            )
            progress.progress(
                (i + 1) / len(identifiers),
                text=f"已处理 {i + 1}/{len(identifiers)}",
            )
        progress.empty()

        success_count = sum(1 for r in results if r["状态"].startswith("✅"))
        total = len(results)
        if success_count == total:
            st.success(f"全部 {total} 个事件创建成功，匹配的 Live Flow 将自动触发")
        elif success_count == 0:
            st.error(f"全部 {total} 个事件创建失败")
        else:
            st.warning(f"成功 {success_count} 个，失败 {total - success_count} 个")

        st.dataframe(results, use_container_width=True, hide_index=True)

        # 失败详情可展开查看原始响应（需在循环中保存原始 result 才能展示完整 JSON）
        # 为保证代码简洁，此处仅展示摘要；如需查看原始响应可将 results 改为保存 (ok, result)


# ============================================================
# 6. 侧边栏：当前配置摘要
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
