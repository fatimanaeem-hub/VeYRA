# Final RL test: FT policies through the gateway, Munich and Vienna

## Both cities (40 runs)

| Policy | RL reward per run (higher is better) | Reading → final (mean of run medians) | Honest readings final | Lies finalised | E per 1,000 final | FT mean | FT changes per run | FTs used |
|---|---|---|---|---|---|---|---|---|
| Fixed FT 10 (current design) | -104.6 | 46.3 s | 52% | 51 | 0.06 | 10.0 | 0.0 | 1.0 |
| Fixed FT 4 (best fixed, picked on training runs) | -75.7 | 28.5 s | 73% | 79 | 3.33 | 4.0 | 0.0 | 1.0 |
| Hand rule (eps picked on training runs) | -62.4 | 21.4 s | 79% | 66 | 4.21 | 3.3 | 6.5 | 3.8 |
| RL agent v2 (1 Dec) | -74.8 | 30.9 s | 66% | 58 | 1.41 | 5.3 | 5.9 | 3.8 |
| RL agent v3 (trained) | -69.3 | 27.0 s | 70% | 51 | 2.50 | 4.8 | 4.2 | 3.5 |

Agent v3 minus each policy, RL reward per run (mean, 95% interval):

- vs Fixed FT 10 (current design): +35.2 (+25.5 to +45.0) - v3 better
- vs Fixed FT 4 (best fixed, picked on training runs): +6.3 (-0.3 to +12.4) - no clear difference
- vs Hand rule (eps picked on training runs): -7.0 (-13.2 to -1.2) - v3 worse
- vs RL agent v2 (1 Dec): +5.4 (-1.0 to +11.7) - no clear difference

## Munich (20 runs)

| Policy | RL reward per run (higher is better) | Reading → final (mean of run medians) | Honest readings final | Lies finalised | E per 1,000 final | FT mean | FT changes per run | FTs used |
|---|---|---|---|---|---|---|---|---|
| Fixed FT 10 (current design) | -120.7 | 44.4 s | 57% | 29 | 0.01 | 10.0 | 0.0 | 1.0 |
| Fixed FT 4 (best fixed, picked on training runs) | -82.3 | 27.0 s | 78% | 37 | 2.42 | 4.0 | 0.0 | 1.0 |
| Hand rule (eps picked on training runs) | -64.8 | 20.8 s | 83% | 34 | 2.42 | 3.2 | 6.2 | 3.6 |
| RL agent v2 (1 Dec) | -89.0 | 31.9 s | 67% | 32 | 0.91 | 5.9 | 6.8 | 4.1 |
| RL agent v3 (trained) | -81.5 | 29.4 s | 73% | 30 | 1.50 | 5.3 | 4.0 | 3.5 |

Agent v3 minus each policy, RL reward per run (mean, 95% interval):

- vs Fixed FT 10 (current design): +39.2 (+24.0 to +55.0) - v3 better
- vs Fixed FT 4 (best fixed, picked on training runs): +0.9 (-10.1 to +11.1) - no clear difference
- vs Hand rule (eps picked on training runs): -16.6 (-25.7 to -8.7) - v3 worse
- vs RL agent v2 (1 Dec): +7.6 (-4.5 to +19.9) - no clear difference

## Vienna (20 runs)

| Policy | RL reward per run (higher is better) | Reading → final (mean of run medians) | Honest readings final | Lies finalised | E per 1,000 final | FT mean | FT changes per run | FTs used |
|---|---|---|---|---|---|---|---|---|
| Fixed FT 10 (current design) | -88.5 | 48.3 s | 44% | 22 | 0.16 | 10.0 | 0.0 | 1.0 |
| Fixed FT 4 (best fixed, picked on training runs) | -69.0 | 30.0 s | 65% | 42 | 4.93 | 4.0 | 0.0 | 1.0 |
| Hand rule (eps picked on training runs) | -59.9 | 22.0 s | 74% | 32 | 7.21 | 3.4 | 6.8 | 3.9 |
| RL agent v2 (1 Dec) | -60.5 | 29.9 s | 63% | 26 | 2.20 | 4.8 | 5.0 | 3.5 |
| RL agent v3 (trained) | -57.2 | 24.6 s | 66% | 21 | 4.16 | 4.4 | 4.4 | 3.4 |

Agent v3 minus each policy, RL reward per run (mean, 95% interval):

- vs Fixed FT 10 (current design): +31.2 (+19.6 to +43.1) - v3 better
- vs Fixed FT 4 (best fixed, picked on training runs): +11.8 (+4.5 to +18.6) - v3 better
- vs Hand rule (eps picked on training runs): +2.7 (-3.3 to +9.0) - no clear difference
- vs RL agent v2 (1 Dec): +3.3 (+0.2 to +6.1) - v3 better

