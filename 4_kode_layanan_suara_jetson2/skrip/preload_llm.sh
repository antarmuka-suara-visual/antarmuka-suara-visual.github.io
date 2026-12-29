#!/usr/bin/env bash
# Muat LLM ke GPU lebih dulu dengan pengaturan SAMA seperti aplikasi (num_ctx 3072), terkunci di memori.
for i in $(seq 1 30); do curl -s -m2 http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 1; done
curl -s -m120 http://127.0.0.1:11434/api/generate -d '{"model":"qwen2.5:1.5b","prompt":"hai","stream":false,"keep_alive":-1,"options":{"num_ctx":3072,"num_predict":1}}' >/dev/null
