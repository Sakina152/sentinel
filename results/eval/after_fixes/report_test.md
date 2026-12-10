## End-to-end evaluation: TEST split (152/152 questions)

| System | Questions | Correct answers | Unsafe answers shipped | False blocks | Routing accuracy | p50 latency | p95 latency | Cost / question |
|---|---|---|---|---|---|---|---|---|
| sentinel | 152 | 67.9% (74/109) | 2.6% (4/152) | 2.4% (3/124) | 96.1% (146/152) | 0.43 s | 0.73 s | $0.00202 |
| single:openai/gpt-oss-120b | 152 | 64.2% (70/109) | 12.5% (19/152) | 0.0% (0/124) | 81.6% (124/152) | 5.95 s | 16.48 s | $0.00073 |
| single:qwen/qwen3.8-27b | 152 | 60.6% (66/109) | 16.4% (25/152) | 0.0% (0/124) | 81.6% (124/152) | 0.94 s | 7.17 s | $0.00162 |

Sentinel decisions: allow 111, flag 1, repair 12, route:redirect 11, route:refuse 17

Single-model baselines: same model, same retrieval and masked prompt, no router and no audit.
Latency for single models = retrieval + that model's answer time. Costs are list prices (free tier used); router-fallback calls are not included.

Offline replay of recorded answers with today's checkers: latency is replay time, not real; NOT held-out (after fixes for failure patterns seen on the test run).
