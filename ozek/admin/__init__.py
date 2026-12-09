"""Admin surface for the Ozek web UI: local models, Hub, jobs, config, logs.

Everything here is optional at runtime: heavy deps (``huggingface_hub``, MLX)
are imported lazily so the offline unit suite only needs PyYAML.
"""
