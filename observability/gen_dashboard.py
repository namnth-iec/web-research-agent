"""Sinh observability/grafana/dashboards/agent.json (Grafana đọc file JSON đó). Sửa dashboard ở đây rồi chạy lại:
.venv/Scripts/python observability/gen_dashboard.py
"""
import json
import os

PROM = {"uid": "prometheus"}
TEMPO = {"uid": "tempo"}
panels = []
_id = [0]


def nid():
    _id[0] += 1
    return _id[0]


def row(title, y):
    panels.append({"id": nid(), "type": "row", "title": title, "collapsed": False,
                   "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})


def target(expr, legend="", instant=False, fmt=None, ref=None):
    t = {"expr": expr, "legendFormat": legend, "datasource": PROM}
    if instant:
        t["instant"], t["range"] = True, False
    if fmt:
        t["format"] = fmt
    if ref:
        t["refId"] = ref
    return t


def stat(title, expr, x, y, w=4, h=4, unit="short", color="green", steps=None, decimals=None, desc=""):
    d = {"unit": unit, "color": {"mode": "thresholds"},
         "thresholds": {"mode": "absolute", "steps": steps or [{"color": color, "value": None}]}}
    if decimals is not None:
        d["decimals"] = decimals
    panels.append({"id": nid(), "type": "stat", "title": title, "description": desc, "datasource": PROM,
                   "gridPos": {"x": x, "y": y, "w": w, "h": h}, "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "none"},
                   "targets": [target(f"{expr} or vector(0)", instant=True)]})


def bars(title, targets, x, y, w=8, h=8, unit="short", decimals=None, desc=""):
    d = {"unit": unit, "color": {"mode": "palette-classic"}, "min": 0}
    if decimals is not None:
        d["decimals"] = decimals
    panels.append({"id": nid(), "type": "bargauge", "title": title, "description": desc, "datasource": PROM,
                   "gridPos": {"x": x, "y": y, "w": w, "h": h}, "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                               "reduceOptions": {"calcs": ["lastNotNull"]}},
                   "targets": [target(e, l, instant=True) for e, l in targets]})


def series(title, targets, x, y, w=12, h=8, unit="short", desc=""):
    panels.append({"id": nid(), "type": "timeseries", "title": title, "description": desc, "datasource": PROM,
                   "gridPos": {"x": x, "y": y, "w": w, "h": h},
                   "fieldConfig": {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 10}}, "overrides": []},
                   "targets": [target(e, l) for e, l in targets]})


def trace_table(title, query, x, y, w=12, h=10, table_type="traces"):
    # Panel "traces" chỉ vẽ một trace theo ID; kết quả tìm TraceQL là danh sách nên phải dùng bảng (bấm Trace ID để mở)
    panels.append({"id": nid(), "type": "table", "title": title, "datasource": TEMPO,
                   "gridPos": {"x": x, "y": y, "w": w, "h": h},
                   "targets": [{"datasource": TEMPO, "queryType": "traceql", "query": query, "limit": 20, "tableType": table_type,
                                "refId": "A"}]})


RED = [{"color": "green", "value": None}, {"color": "red", "value": 1}]
REQ = "agent_requests_total"
TOOL = "agent_tool_calls_total"
COST = "agent_request_cost_usd"
DUR = "agent_request_duration_milliseconds"
PCOST = "agent_pipeline_cost_usd"
PDUR = "agent_pipeline_duration_milliseconds"


def tot(selector):
    """Tổng của counter/histogram trong khoảng thời gian đang chọn, sống qua restart. Mỗi process (app, run_eval,
    stress test) là một chuỗi riêng đếm từ 0 và collector bỏ chuỗi im lặng quá 5 phút, nên đọc giá trị tức thời
    chỉ thấy process đang chạy. Lấy đỉnh của từng chuỗi trong lịch sử Prometheus rồi cộng."""
    return f"max_over_time({selector}[$__range])"

# ── Tổng quan ──
row("Tổng quan (cộng dồn trong khoảng thời gian đang chọn)", 0)
stat("Agents đang có", "count(count by (agent) (agent_info))", 0, 1, color="blue")
stat("Request thành công", f'sum({tot(REQ + '{status="ok"}')})', 4, 1)
stat("Request thất bại", f'sum({tot(REQ + '{status="error"}')})', 8, 1, steps=RED)
stat("Tool call thành công", f'sum({tot(TOOL + '{status="success"}')})', 12, 1, color="purple")
stat("Tool call thất bại", f'sum({tot(TOOL + '{status="error"}')})', 16, 1, steps=RED)
stat("Tổng chi phí LLM", f"sum({tot('agent_llm_cost_usd_total')})", 20, 1, unit="currencyUSD", decimals=4, color="orange")

# ── Agents ──
row("Agents", 5)
panels.append({
    "id": nid(), "type": "table", "title": "Danh sách agents: model, request OK/lỗi, chi phí và thời gian trung bình / request",
    "datasource": PROM, "gridPos": {"x": 0, "y": 6, "w": 24, "h": 9},
    "fieldConfig": {"defaults": {}, "overrides": [
        {"matcher": {"id": "byName", "options": "Chi phí TB / request"},
         "properties": [{"id": "unit", "value": "currencyUSD"}, {"id": "decimals", "value": 5}]},
        {"matcher": {"id": "byName", "options": "Thời gian TB / request"}, "properties": [{"id": "unit", "value": "ms"}]},
        {"matcher": {"id": "byName", "options": "Request lỗi"},
         "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
                        {"id": "thresholds", "value": {"mode": "absolute", "steps": RED}}]},
    ]},
    "targets": [
        target("max by (agent, model) (agent_info)", instant=True, fmt="table", ref="A"),
        target(f'sum by (agent) ({tot(REQ + '{status="ok"}')})', instant=True, fmt="table", ref="B"),
        target(f'sum by (agent) ({tot(REQ + '{status="error"}')})', instant=True, fmt="table", ref="C"),
        target(f"sum by (agent) ({tot(COST + '_sum')}) / sum by (agent) ({tot(COST + '_count')})", instant=True, fmt="table", ref="D"),
        target(f"sum by (agent) ({tot(DUR + '_sum')}) / sum by (agent) ({tot(DUR + '_count')})", instant=True, fmt="table", ref="E"),
    ],
    "transformations": [
        {"id": "merge", "options": {}},
        {"id": "organize", "options": {
            "excludeByName": {"Time": True, "Value #A": True},
            "renameByName": {"agent": "Agent", "model": "Model", "Value #B": "Request OK", "Value #C": "Request lỗi",
                             "Value #D": "Chi phí TB / request", "Value #E": "Thời gian TB / request"}}},
    ],
})

# ── Requests ──
row("Requests: thành công / thất bại", 15)
bars("Request theo agent và trạng thái", [(f"sum by (agent, status) ({tot(REQ)})", "{{agent}} · {{status}}")], 0, 16, w=8)
series("Requests / phút theo agent", [(f"sum by (agent, status) (rate({REQ}[$__rate_interval]) * 60)", "{{agent}} · {{status}}")],
       8, 16, w=10)
bars("Pipeline runs theo trạng thái", [(f"sum by (status, trigger) ({tot('agent_pipeline_runs_total')})", "{{status}} · {{trigger}}")],
     18, 16, w=6)

# ── Tools ──
row("Tool calls: thành công / thất bại", 24)
bars("Tool calls theo tool và trạng thái", [(f"sum by (tool, status) ({tot(TOOL)})", "{{tool}} · {{status}}")], 0, 25, w=8)
series("Tool calls / phút", [(f"sum by (tool, status) (rate({TOOL}[$__rate_interval]) * 60)", "{{tool}} · {{status}}")], 8, 25, w=8)
series("Tool latency P95", [("histogram_quantile(0.95, sum by (le, tool) (rate(agent_tool_latency_milliseconds_bucket[$__rate_interval])))",
                             "{{tool}}")], 16, 25, w=8, unit="ms")

# ── Tìm kiếm web ──
WEB = 'tool=~"web_search|news_search|fetch_url"'
LAT = "agent_tool_latency_milliseconds"
row("Tìm kiếm web (Tavily)", 33)
stat("Lượt gọi web", f"sum({tot(TOOL + '{' + WEB + '}')})", 0, 34, w=3, color="purple")
stat("Lượt lỗi", f"sum({tot(TOOL + '{status="error", ' + WEB + '}')})", 3, 34, w=3, steps=RED)
stat("Lượt rỗng", f"sum({tot('agent_tavily_empty_total')})", 6, 34, w=3,
     steps=[{"color": "green", "value": None}, {"color": "orange", "value": 1}], desc="Tavily trả lời nhưng không có kết quả nào")
stat("Thời gian TB / lượt", f"sum({tot(LAT + '_sum{' + WEB + '}')}) / sum({tot(LAT + '_count{' + WEB + '}')})", 9, 34, unit="ms",
     color="blue")
stat("Thời gian P95 / lượt", f"histogram_quantile(0.95, sum by (le) ({tot(LAT + '_bucket{' + WEB + '}')}))", 13, 34, unit="ms",
     color="blue", desc="95% số lượt nhanh hơn mức này. Ước lượng từ bucket, tối đa hiện 10 giây")
stat("Web TB / câu chat", f"sum({tot(LAT + '_sum{agent="chat", ' + WEB + '}')}) / sum({tot(DUR + '_count{agent="chat"}')})",
     17, 34, unit="ms", color="blue", desc="Tổng thời gian gọi web chia mọi câu chat, kể cả câu không tìm web. So với 'Thời gian TB / câu chat'")
stat("Credit Tavily", f"sum({tot('agent_tavily_credits_total')})", 21, 34, w=3, color="orange", desc="Số credit do API Tavily trả về")
bars("Thời gian TB / P95 theo công cụ", [
    (f"sum by (tool) ({tot(LAT + '_sum{' + WEB + '}')}) / sum by (tool) ({tot(LAT + '_count{' + WEB + '}')})", "{{tool}} · TB"),
    (f"histogram_quantile(0.95, sum by (le, tool) ({tot(LAT + '_bucket{' + WEB + '}')}))", "{{tool}} · P95"),
], 0, 38, w=7, h=10, unit="ms")
bars("Lượt gọi theo agent và công cụ", [(f"sum by (agent, tool) ({tot(TOOL + '{' + WEB + '}')})", "{{agent}} · {{tool}}")], 7, 38, w=6, h=10)
trace_table("Từng lượt gọi web (cột Duration = mất bao lâu)", '{ name = "tool.pipeline" && span.tool.name =~ "web_search|news_search|fetch_url" }'
            ' | select(span.tool.name, span.agent.name)', 13, 38, w=11, table_type="spans")
# Bỏ cột thừa để cột Duration không bị đẩy ra ngoài khung
panels[-1]["transformations"] = [{"id": "organize", "options": {
    "excludeByName": {name: True for name in ("traceIdHidden", "traceService", "traceName", "name")}}}]
panels[-1]["fieldConfig"] = {"defaults": {"custom": {"minWidth": 90}}, "overrides": [
    {"matcher": {"id": "byName", "options": "Start time"}, "properties": [{"id": "custom.width", "value": 160}]}]}

# ── Chi phí ──
row("Chi phí / request", 48)
bars("Chi phí TB / request theo agent", [(f"sum by (agent) ({tot(COST + '_sum')}) / sum by (agent) ({tot(COST + '_count')})", "{{agent}}")],
     0, 49, w=8, unit="currencyUSD", decimals=5)
bars("Chi phí P95 / request theo agent", [(f"histogram_quantile(0.95, sum by (le, agent) ({tot(COST + '_bucket')}))", "{{agent}}")],
     8, 49, w=8, unit="currencyUSD", decimals=4,
     desc="Ước lượng từ bucket histogram; số chính xác xem cột trung bình")
stat("Chi phí TB / pipeline run", f"sum({tot(PCOST + '_sum')}) / sum({tot(PCOST + '_count')})", 16, 49, unit="currencyUSD", decimals=4,
     color="orange", desc="Một run = mọi email trong lần chạy, mỗi email qua 7 agent")
stat("Chi phí TB / email (pipeline)", f'sum({tot(COST + '_sum{agent=~"email|web_research|company_info|calendar|memory|report|human_approval"}')}) '
     f'/ sum({tot(COST + '_count{agent="email"}')})', 20, 49, unit="currencyUSD", decimals=4, color="orange",
     desc="Tổng chi phí 7 agent chia số email đã qua Email Agent")
series("Chi phí / phút theo agent", [("sum by (agent) (rate(agent_llm_cost_usd_total[$__rate_interval]) * 60)", "{{agent}}")],
       16, 53, w=8, h=4, unit="currencyUSD")

# ── Thời gian ──
row("Thời gian / request", 57)
bars("Thời gian TB / request theo agent", [(f"sum by (agent) ({tot(DUR + '_sum')}) / sum by (agent) ({tot(DUR + '_count')})", "{{agent}}")],
     0, 58, w=8, unit="ms")
bars("Thời gian P95 / request theo agent", [(f"histogram_quantile(0.95, sum by (le, agent) ({tot(DUR + '_bucket')}))", "{{agent}}")],
     8, 58, w=8, unit="ms")
stat("Thời gian TB / pipeline run", f"sum({tot(PDUR + '_sum')}) / sum({tot(PDUR + '_count')})", 16, 58, unit="ms", color="blue")
stat("Thời gian TB / câu chat", f'sum({tot(DUR + '_sum{agent="chat"}')}) / sum({tot(DUR + '_count{agent="chat"}')})', 20, 58, unit="ms",
     color="blue")
series("LLM latency P50 / P95", [
    ("histogram_quantile(0.50, sum by (le) (rate(agent_llm_latency_milliseconds_bucket[$__rate_interval])))", "P50"),
    ("histogram_quantile(0.95, sum by (le) (rate(agent_llm_latency_milliseconds_bucket[$__rate_interval])))", "P95"),
], 16, 62, w=8, h=4, unit="ms")

# ── Security & Approvals ──
row("Security Harness & Human Approval", 66)
stat("Đã chặn", f'sum({tot('agent_security_events_total{action="blocked"}')})', 0, 67, steps=RED,
     desc="Chat injection, secret trong tham số tool, rate limit, vượt ngân sách ngày")
stat("Đã gắn cờ", f'sum({tot('agent_security_events_total{action="flagged"}')})', 0, 71,
     steps=[{"color": "green", "value": None}, {"color": "orange", "value": 1}],
     desc="Email / file đính kèm / trang web có câu ra lệnh cho AI: pipeline vẫn chạy, briefing bị gắn cờ")
bars("Sự kiện bảo mật theo nguồn và rule", [(f"sum by (source, rule, action) ({tot('agent_security_events_total')})",
                                             "{{action}} · {{source}} · {{rule}}")], 4, 67, w=10)
bars("Approvals theo trạng thái", [(f"sum by (status) ({tot('agent_approvals_total')})", "{{status}}")], 14, 67, w=10)

# ── LLM ──
row("LLM", 75)
series("LLM calls / phút theo agent", [("sum by (agent) (rate(agent_llm_calls_total[$__rate_interval]) * 60)", "{{agent}}")],
       0, 76, w=12)
series("Tokens / phút", [("sum(rate(agent_llm_input_tokens_total[$__rate_interval]) * 60)", "input"),
                         ("sum(rate(agent_llm_output_tokens_total[$__rate_interval]) * 60)", "output")], 12, 76, w=12)

# ── Traces ──
row("Trace + span từng request (bấm Trace ID để xem span)", 84)
trace_table("Pipeline runs (pipeline.run → email → 7 agent → llm.call / tool.pipeline)", '{ name = "pipeline.run" }', 0, 85)
trace_table("Chat requests (security.check → agent.run → llm.call / tool.pipeline)",
            '{ name = "agent.run" && span.agent.name = "chat" }', 12, 85)

dashboard = {
    "uid": "ai-agent-overview",
    "title": "Web Research Agent – AgentOps",
    "description": "Agents, request/tool thành công-thất bại, chi phí và thời gian mỗi request, security, approvals, trace",
    "tags": ["ai-agent", "opentelemetry", "agentops"],
    "timezone": "browser",
    "refresh": "10s",
    "time": {"from": "now-24h", "to": "now"},
    "schemaVersion": 38,
    "panels": panels,
}
with open(os.path.join(os.path.dirname(__file__), "grafana", "dashboards", "agent.json"), "w", encoding="utf-8") as f:
    json.dump(dashboard, f, ensure_ascii=False, indent=1)
print(len(panels), "panels")
