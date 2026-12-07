# Fine-tuned LLM: before vs after the evidence-driven retrain

Same base model (Qwen2.5-1.5B-Instruct), same LoRA/QLoRA settings, same live report path (merged model, compiled greedy generation, the pipeline's post-check). **Before** = the old adapter with the old prompt; **after** = the retrained adapter with the prompt that now carries an EVIDENCE line.

Held-out = the first 50 rows of `data/llm_finetune/eval.jsonl` (not trained on). Demo = the `demo.py` script (SimSource seed 7) through the real pipeline; only the events that reach the LLM are counted.


## 50 held-out samples

| metric | before | after |
|---|---|---|
| post-check pass rate | 33/50 (66 %) | 50/50 (100 %) |
| template_fallback rate | 17/50 (34 %) | 0/50 (0 %) |
| mismatch cases marked UNCERTAIN | 15/16 (94 %) | 16/16 (100 %) |
| average generation time | 4.37 s | 5.45 s |

<details><summary>before: why reports failed (17)</summary>

- mismatch: claims heating but the sensors do not show it: 'Self-heating in one cell.'
- mismatch: claims heating but the sensors do not show it: 'heating was seen on other rigs, so this is a new pattern.'; claims heating but the sensors do not show it: 'Self-heating in one cell.'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'; claims venting but the sensors do not show it: 'The cell has vented internally.'
- mismatch: numbers not in the readings: 20; claims heating but the sensors do not show it: 'Self-heating in one cell.'; claims heating but the sensors do not show it: 'The neighbours are 20-30 % hotter than the surrounding air, whi
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'; claims venting but the sensors do not show it: 'swelling up to 1.1 % and venting at 0 s hiss.'; claims swelling but the sensors do not show it: 'swellin
- low_conf: claims heating but the sensors do not show it: 'cell 2 swelled (peak 35.6 %), vented (7 s hiss) and is now heating at -0.2 C/min'; claims heating but the sensors do not show it: 'Self-accelerating heating after venting.'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- mismatch: claims venting but the sensors do not show it: 'Venting detected:'
- deflating: claims heating but the sensors do not show it: 'swelling up to 21.0 %, venting hiss of 9 s, and the hottest cell at 32.4 C risin'
- mismatch: claims heating but the sensors do not show it: 'Self-heating in one cell.'
- low_conf: claims heating but the sensors do not show it: 'cell 2 swelled (peak 20.4 %), vented (5 s hiss) and is now heating at -0.4 C/min'; claims heating but the sensors do not show it: 'Self-accelerating heating after venting.'
- mismatch: claims heating but the sensors do not show it: 'Self-heating in one cell.'
- mismatch: claims heating but the sensors do not show it: 'Cell 2 is heating at 0.7 C/min (hottest 33.1 C, neighbours 32.2/32.6 C, swell 0.'; claims heating but the sensors do not show it: 'Self-heating in one cell is the earliest 

</details>

## demo.py events sent to the LLM

| metric | before | after |
|---|---|---|
| post-check pass rate | 4/7 (57 %) | 7/7 (100 %) |
| template_fallback rate | 3/7 (43 %) | 0/7 (0 %) |
| mismatch cases marked UNCERTAIN | 4/4 (100 %) | 4/4 (100 %) |
| average generation time | 6.4 s | 6.98 s |

Demo events in total: before 9 (RAG hits 2), after 9 (RAG hits 2).

<details><summary>before: why reports failed (3)</summary>

- full_runaway/critical: claims venting but the sensors do not show it: 'Venting detected:'
- full_runaway/high: claims venting but the sensors do not show it: 'swelling up to 8.0 %, venting hiss of 0 s, and the hottest cell at 27.4 C.'; claims venting but the sensors do not show it: 'Self-accelerating heating after venting.'; clai
- full_runaway/critical: claims heating but the sensors do not show it: 'cell 2 swelled (peak 28.7 %), vented (9 s hiss) and is now heating at 0.0 C/min '; claims heating but the sensors do not show it: 'Self-accelerating heating after venting.'

</details>

## Training run

QLoRA 4-bit, 1345 train / 149 eval examples, eval loss 2.082 -> 0.0260, 46.2 min. LoRA 16/32, 2 epochs, lr 0.0002, batch 2 x accum 8, max_len 1280.

## Note: intermediate run (v1)

A first retrain reached 42/50 (84 %) held-out and 6/7 demo. 7 of its 8 failures were one bug in the new
training targets: mismatch notes said "confidence lowered from 0.48 to 0.24", but the prompt only shows the
lowered value, so the model had to guess the first number. The targets now quote only the lowered value
and the adapter was retrained (results above). v1 details: `outputs/reports/retrain_eval_after_v1.json`.
