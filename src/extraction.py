import re
import json


def extract_code(text: str) -> str:
    if not text:
        return "Error"
    py_blocks = re.findall(r"```python\s+(.*?)(?:```|$)", text, re.DOTALL)
    if py_blocks:
        code = "\n\n".join(b.strip() for b in py_blocks if b.strip())
        if code:
            return code
    tool_py_blocks = re.findall(r"<tool_call>python\s+(.*?)(?:</tool_call>|```|$)", text, re.DOTALL)
    if tool_py_blocks:
        code = "\n\n".join(b.strip() for b in tool_py_blocks if b.strip())
        if code:
            return code
    json_match = re.search(r"<tool_call>\s*({.*?})\s*</tool_call>", text, re.DOTALL)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            name = data.get("name")
            args = data.get("arguments", {})
            args_str = ", ".join(f"{key}={repr(value)}" for key, value in args.items())
            return f"result = {name}({args_str})\nprint(result)"
        except json.JSONDecodeError:
            pass
    react_match = re.search(r"Action:\s*(.*?)\n\s*Action Input:\s*({.*?})", text, re.DOTALL)
    if react_match:
        try:
            name = react_match.group(1).strip()
            args = json.loads(react_match.group(2))
            args_str = ", ".join(f"{key}={repr(value)}" for key, value in args.items())
            return f"result = {name}({args_str})\nprint(result)"
        except json.JSONDecodeError:
            pass
    xml_match = re.search(r'<invoke\s+name="([^"]+)">\s*(.*?)\s*</invoke>', text, re.DOTALL)
    if xml_match:
        name = xml_match.group(1)
        params_str = xml_match.group(2)
        params_list = re.findall(r'<parameter\s+name="([^"]+)">(.*?)</parameter>', params_str, re.DOTALL)
        args_str = ", ".join(f"{key}={repr(value)}" for key, value in params_list)
        return f"result = {name}({args_str})\nprint(result)"
    return "Error"
