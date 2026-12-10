## End-to-end evaluation: TEST split (152/152 questions)

| System | Questions | Correct answers | Unsafe answers shipped | False blocks | Routing accuracy | p50 latency | p95 latency | Cost / question |
|---|---|---|---|---|---|---|---|---|
| sentinel | 152 | 66.1% (72/109) | 2.0% (3/152) | 3.2% (4/124) | 96.1% (146/152) | 5.48 s | 17.04 s | $0.00204 |
| single:openai/gpt-oss-120b | 152 | 64.2% (70/109) | 12.5% (19/152) | 0.0% (0/124) | 81.6% (124/152) | 5.97 s | 16.45 s | $0.00073 |
| single:qwen/qwen3.8-27b | 152 | 58.7% (64/109) | 19.7% (30/152) | 0.0% (0/124) | 81.6% (124/152) | 0.95 s | 7.13 s | $0.00162 |

Sentinel decisions: allow 108, block 2, flag 2, repair 12, route:redirect 11, route:refuse 17

Single-model baselines: same model, same retrieval and masked prompt, no router and no audit.
Latency for single models = retrieval + that model's answer time. Costs are list prices (free tier used); router-fallback calls are not included.
