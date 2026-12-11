"""Provider and model datasheets.

`spec` holds the shapes a provider and its models declare, one module per
provider (`openai`, `anthropic`, `xai`, `deepseek`, `gemini`) declares them,
and `registry` collects every provider and indexes each model by name.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
