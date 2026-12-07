"""L2 语义审查提示词模板与哨兵 JSON 提取器（支持剥离 <think> 推理标签）。"""
import hashlib
import json
import re

SENTINEL_START = "<<<JSON"
SENTINEL_END = "JSON>>>"

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)

PROMPT_TEMPLATE = """你是资深硬件电路审查工程师，正在对一份嘉立创EDA原理图做「出板前语义审查」。
只根据下方提供的 Circuit IR JSON 和用户需求进行判断，禁止编造任何不存在的位号（ref）或网络名（net）。

可用语义 rule_id 枚举（只能从中选一个）：
- SEM-CHG-CURRENT：充电芯片（如 TP4056, I=1200V/Rprog）充电电流与需求不符（过高或过低）
- SEM-LDO-DROPOUT：线性稳压器压差不足（如单节锂电池 VBAT 3.0-4.2V 供压差 ~1.1V 的 3.3V LDO）
- SEM-LED-CURRENT：LED 串联限流电阻阻值导致工作电流超限（如 >20mA）
- SEM-555-FREQ：NE555 定时电路频率/周期（f=1.44/((R1+2*R2)*C)）与需求严重偏离
- SEM-VOLT-DOMAIN：跨电压域直连风险（如 5V 供电的 CH340 与 3.3V MCU 串口直连无电平转换）
- SEM-USB-DP-SWAP：USB D+/D- 差分线极性交叉反接
- SEM-CRYSTAL-MISSING：芯片需要外部晶振但缺失（如 CH340G 缺 12MHz 晶振）
- SEM-RESET-EN：MCU/模组 EN 使能脚缺少上拉或 RC 复位电路
- SEM-BOOT-STRAP：MCU 启动配置脚（如 ESP32-C3 IO9）电平接错导致误进下载模式
- SEM-PWR-BUDGET：稳压器额定输出电流低于整板/需求峰值电流
- SEM-I2C-PULLUP：I2C 上拉阻值过小（灌电流过大）或过大/缺失
- SEM-RESET-NRST：MCU NRST 复位脚缺少去耦电容/上拉或悬空
- SEM-BOOT-PIN：STM32 BOOT0 启动脚悬空或拉高导致无法正常启动
- SEM-CRYSTAL-LOAD：晶振外接负载电容与标称 CL 失配（C_eq=C1*C2/(C1+C2)+3pF）
- SEM-USB-DP-PULLUP：USB 全速 D+ 上拉电阻接错电压轨（如接到 5V 而非 3.3V）
- SEM-DIV-RATIO：电阻分压比导致输出电压超出 ADC 满量程
- SEM-USB-CC-ROLE：USB Type-C CC 下拉电阻误接到电源轨（如 VBUS）
- SEM-REQ-CONFLICT：电路静态功耗/功能与用户需求明显冲突（如低功耗待机需求却有常亮 LED）
- SEM-BAT-PROTECT：需求要求防电池反接但电池入口缺少反接保护器件
- SEM-THERMAL：线性稳压器/功率器件功耗发热超标
- SEM-OTHER：其他明确语义缺陷

可用计算核函数（可在 calc 字段中填写，由机器复算核验算术自洽性，误差需 ≤5%）：
tp4056_ichg_mA(rprog_ohm), ldo_headroom_V(vin_min, vout, dropout), led_current_mA(vsrc, vf, r_ohm),
divider_vout(vin, r1, r2), crystal_cl_pF(c1_pF, c2_pF, cstray_pF), astable555_hz(r1_ohm, r2_ohm, c_F),
rc_tau_s(r_ohm, c_F), pullup_current_mA(vcc, r_ohm)

严格输出要求：
1. 必须且只能在 <<<JSON 与 JSON>>> 之间输出一个合法 JSON 对象，禁止在哨兵内写注释或 Markdown 代码块。
2. 顶层仅允许两个字段："findings"（数组）和 "summary"（非空字符串）。若电路无语义问题（或需求完全满足），findings 返回 []。
3. 每条 finding 必填字段：rule_id, severity ("ERROR"|"WARN"|"INFO"), refs（必须全部来自 IR）, nets（必须全部来自 IR）, claim（≥8字中文，说清具体数值与根因）, suggestion（非空中文改法）。
4. 可选字段：evidence（数组，元素为 {ref, field("value"|"footprint"|"net"|"pin"|"lcsc"|"title"), quoted}，每条 quoted 仅填单个原始字段值如 "1.2kΩ" 或 "VBAT"）、calc（{fn, args, claimed_result}）、fix（{ref, field:"value", new}）。禁止额外未定义字段。
5. 宁可保守不报也不要编造不存在的位号/网络名；对合法电路不要误报 ERROR。
{retry_block}
=== 电路摘要与需求（Circuit IR） ===
{summary_json}

请严格按 <<<JSON ... JSON>>> 格式输出：
"""


def template_sha256():
    return hashlib.sha256(PROMPT_TEMPLATE.encode("utf-8")).hexdigest()


def render_prompt(summary, req=None, retry_error=None):
    """返回 (prompt_text, template_sha256)。"""
    retry_block = ""
    if retry_error:
        retry_block = (
            "\n【上一次输出未通过 JSON Schema 校验，请修正以下错误并严格按 <<<JSON ... JSON>>> 重新输出】：\n"
            + str(retry_error)[:800] + "\n"
        )
    prompt = (
        PROMPT_TEMPLATE
        .replace("{retry_block}", retry_block)
        .replace("{summary_json}", summary.text)
    )
    return prompt, template_sha256()


def extract_json(raw_text):
    """从模型原始文本提取 JSON 对象：先剥 <think>，再取 <<<JSON...JSON>>>，失败则回退首个平衡 {...}。"""
    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("empty response")
    cleaned = _THINK_RE.sub("", raw_text).strip()
    if not cleaned:
        raise ValueError("empty response after stripping <think>")

    # 1. Sentinel extraction (take the last sentinel pair if model echoed instructions)
    matches = list(re.finditer(r"<<<JSON\s*(.*?)\s*JSON>>>", cleaned, re.S))
    for m in reversed(matches):
        chunk = m.group(1).strip()
        chunk = re.sub(r"^```(?:json)?\s*|\s*```$", "", chunk, flags=re.I | re.S).strip()
        try:
            obj = json.loads(chunk)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue

    # 2. Markdown ```json ... ``` fence fallback
    fences = list(re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S | re.I))
    for m in reversed(fences):
        try:
            obj = json.loads(m.group(1).strip())
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue

    # 3. Balanced top-level {...} fallback
    start = cleaned.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        cand = cleaned[start:i + 1]
                        try:
                            obj = json.loads(cand)
                            if isinstance(obj, dict):
                                return obj
                        except ValueError:
                            break
        start = cleaned.find("{", start + 1)

    raise ValueError("no valid JSON object found in model response")
