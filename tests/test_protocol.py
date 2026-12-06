from afcc.providers import _openai_payload


def test_anthropic_system_and_tools_are_translated():
    body = {
        "system": "You are a coding agent.",
        "messages": [{"role": "assistant", "content": [
            {"type": "text", "text": "I will inspect the file."},
            {"type": "tool_use", "id": "call_1", "name": "read_file",
             "input": {"path": "README.md"}},
        ]}],
        "tools": [{"name": "read_file", "description": "Read a file",
                   "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}}],
        "max_tokens": 1000,
    }
    payload = _openai_payload(body, "test-model", False)
    assert payload["messages"][0] == {"role": "system", "content": "You are a coding agent."}
    assert payload["messages"][1]["tool_calls"][0]["function"]["name"] == "read_file"
    assert payload["tools"][0]["function"]["parameters"]["type"] == "object"


def test_tool_result_is_translated_to_openai_tool_message():
    body = {"messages": [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "call_1", "content": "file contents"},
    ]}]}
    payload = _openai_payload(body, "test-model", False)
    assert payload["messages"] == [{
        "role": "tool", "tool_call_id": "call_1", "content": "file contents"
    }]
