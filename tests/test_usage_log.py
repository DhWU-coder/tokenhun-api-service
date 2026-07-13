from tokenhub_api_service.usage_log import normalize_usage


def test_normalize_usage_支持_openai() -> None:
    """OpenAI usage 应保留推理 Token。"""
    usage = normalize_usage(
        "openai",
        {
            "prompt_tokens": 10,
            "completion_tokens": 6,
            "total_tokens": 16,
            "completion_tokens_details": {"reasoning_tokens": 2},
        },
    )
    assert usage == {"input": 10, "output": 6, "reasoning": 2, "total": 16}


def test_normalize_usage_支持_anthropic() -> None:
    """Anthropic 输入输出字段应转换为统一结构。"""
    usage = normalize_usage("anthropic", {"input_tokens": 7, "output_tokens": 3})
    assert usage == {"input": 7, "output": 3, "reasoning": 0, "total": 10}


def test_normalize_usage_支持_gemini() -> None:
    """Gemini usageMetadata 应转换为统一结构。"""
    usage = normalize_usage(
        "gemini",
        {"promptTokenCount": 4, "candidatesTokenCount": 5, "thoughtsTokenCount": 2, "totalTokenCount": 11},
    )
    assert usage == {"input": 4, "output": 5, "reasoning": 2, "total": 11}
