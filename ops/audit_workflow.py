"""Read a private n8n export on stdin. Emit only fixed labels and counts."""
import json
import sys

TYPES = {
    "agent": "agent", "memoryPostgresChat": "history", "lmChatOllama": "ollama",
    "toolCalculator": "calculator", "toolHttpRequest": "http_tool",
    "httpRequestTool": "http_tool", "toolWorkflow": "workflow_tool",
    "searXngTool": "search", "webhook": "webhook",
}


def audit(workflow):
    report = []
    for node in workflow.get("nodes", []):
        kind = TYPES.get(node.get("type", "").split(".")[-1])
        if not kind:
            continue
        params = node.get("parameters", {})
        options = params.get("options") or {}
        row = {"kind": kind, "disabled": bool(node.get("disabled"))}
        for field in ("contextWindowLength", "maxIterations", "numCtx", "numPredict", "limit"):
            value = params.get(field, options.get(field))
            if type(value) is int:
                row[field] = value
        for field in ("systemMessage", "toolDescription", "description"):
            text = params.get(field, options.get(field))
            if isinstance(text, str):
                row[field + "_chars"] = len(text)
        report.append(row)
    return report


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        workflows = data if isinstance(data, list) else [data]
        print(json.dumps([audit(workflow) for workflow in workflows], indent=2))
    except (ValueError, TypeError, AttributeError):
        sys.exit("Invalid n8n export")
