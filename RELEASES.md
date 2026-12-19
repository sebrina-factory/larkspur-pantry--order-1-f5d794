# Releases

## 1.0.0

- Sim Hours run: `01a28f12-4a6e-7129-b298-6da54df5d794`, order `larkspur-order-1` (new_product)
- Built by: vdh-stage-loop (builder gemini:gemini-3.5-flash-lite, examiner groq:openai/gpt-oss-120b)
- Stages passed the gate: check_cutoff_thursday_box, check_cutoff_saturday_box, allow_meal_swap, calculate_missing_item_refund, is_office_customer
- Left out by the gate (the app uses the model for these): check_cutoff_tuesday_box, calculate_spoiled_item_credit
- Built at: 2026-12-19T16:15:52Z

## 1.1.0

- Sim Hours run: `01a28f12-4a6e-7129-b298-6da54df5d794`, order `larkspur-change-1` (change)
- Built by: vdh-stage-loop (builder gemini:gemini-3.5-flash-lite, examiner groq:openai/gpt-oss-120b)
- Built at: 2026-12-19T16:36:32Z
- Note: Change order applied to the mold only; the tested helpers in app/rules.py are unchanged. model edits: R2, R5, R6

## 1.2.0

- Sim Hours run: `01a28f12-4a6e-7129-b298-6da54df5d794`, order `larkspur-change-1` (change)
- Built by: vdh-stage-loop (builder gemini:gemini-3.5-flash-lite, examiner groq:openai/gpt-oss-120b)
- Built at: 2026-12-19T17:26:37Z
- Note: Change order applied to the mold only; the tested helpers in app/rules.py are unchanged. model edits: R2, R5, R6
