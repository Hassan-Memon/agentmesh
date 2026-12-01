# Admission trace: before

- commit: `70c725b2142290ef77c9f9fbffbf9d2ec7f270f4` (runtime before the admission gate; traced with the gate commit's `scripts/admission_trace.py` and `cases.json`)
- offline: stub models for every role, no provider configured, non-loopback sockets refused
- cases: `docs/evals/admission/cases.json`
- correct: **7/20** case-mode runs

| case | origin | mode | expected | actual | ok | route | final code | params | report by | router calls | other model calls | tool calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| supported | supplied | deterministic | eligible (eligible) | eligible | yes | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| supported | supplied | model | eligible (eligible) | eligible | yes | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| changed-values | supplied | deterministic | eligible (eligible) | eligible | yes | script | - | span_m=5, load_kn_m=8, section_modulus_mm3=400000, allowable_mpa=250 | template | 0 | 0 | 3 |
| negated-support | supplied | deterministic | abstain (condition_conflict) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| negated-support | supplied | model | abstain (condition_conflict) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| two-spans | supplied | deterministic | abstain (parameter_ambiguous) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| two-spans | supplied | model | abstain (parameter_ambiguous) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| different-task | supplied | deterministic | abstain (request_out_of_scope) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| different-task | supplied | model | abstain (request_out_of_scope) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| missing-parameter | supplied | deterministic | abstain (parameter_missing) | abstain | yes | model | - | - | m | 0 | 3 | 1 |
| missing-parameter | supplied | model | abstain (parameter_ungrounded) | eligible | **NO** | script-router | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 1 | 0 | 3 |
| healthy-paraphrase | added | deterministic | eligible (eligible) | eligible | yes | script | - | span_m=5, load_kn_m=8, section_modulus_mm3=400000, allowable_mpa=250 | template | 0 | 0 | 3 |
| fixed-both-ends | added | deterministic | abstain (condition_conflict) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| point-load-midspan | added | deterministic | abstain (condition_conflict) | eligible | **NO** | script | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| router-paraphrase-grounded | added | deterministic | abstain (parameter_missing) | abstain | yes | model | - | - | m | 0 | 3 | 1 |
| router-paraphrase-grounded | added | model | eligible (eligible) | eligible | yes | script-router | - | span_m=8, load_kn_m=10, section_modulus_mm3=450000, allowable_mpa=165 | template | 1 | 0 | 3 |
| router-value-not-in-text | added | model | abstain (parameter_ungrounded) | eligible | **NO** | script-router | - | span_m=9, load_kn_m=10, section_modulus_mm3=450000, allowable_mpa=165 | template | 1 | 0 | 3 |
| router-other-unit | added | model | abstain (parameter_ungrounded) | eligible | **NO** | script-router | - | span_m=8, load_kn_m=10, section_modulus_mm3=450000, allowable_mpa=165 | template | 1 | 0 | 3 |
| router-missing-plus-conflict | added | model | abstain (condition_conflict) | eligible | **NO** | script-router | - | span_m=8, load_kn_m=10, section_modulus_mm3=450000, allowable_mpa=165 | template | 1 | 0 | 3 |
| router-picks-for-unrecognised-cantilever | added | model | abstain (condition_conflict) | eligible | **NO** | script-router | - | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 1 | 0 | 3 |

## Per case

### supported (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### supported (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### changed-values (deterministic)

> Simply supported beam, span 5 m, uniform load 8 kN/m, section modulus 400000 mm3, allowable stress 250 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 25 kN*m [moment_knm rev 1]. / Bending stress: 62.5 MPa [stress_mpa rev 2]. / Utilization: 0.25 - [utilization rev 3]. / The beam passes in bending.

### negated-support (deterministic)

> Do not use the simply supported beam approximation. Actual beam is a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### negated-support (model)

> Do not use the simply supported beam approximation. Actual beam is a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### two-spans (deterministic)

> Simply supported beam, span 4 m or span 6 m (not yet confirmed), uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### two-spans (model)

> Simply supported beam, span 4 m or span 6 m (not yet confirmed), uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### different-task (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate deflection only.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### different-task (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate deflection only.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### missing-parameter (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m. Calculate bending stress.

- route log: `plan route: model (no workflow matches the goal exactly)`
- answer: Result for: Simply supported beam, span 4 m, uniform load 6 kN/m. / - background: Relevant project material: [LLM providers], [Human in the loop], [Event bus and routing keys]. [background rev 1] / Verification: 0 passed, 0 failed, 0 unverified.

### missing-parameter (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### healthy-paraphrase (deterministic)

> Check this beam for bending: it is simply supported with a span of 5 m and carries a uniform load of 8 kN/m. Section modulus is 400000 mm3; allowable bending stress is 250 MPa. Is it adequate?

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 25 kN*m [moment_knm rev 1]. / Bending stress: 62.5 MPa [stress_mpa rev 2]. / Utilization: 0.25 - [utilization rev 3]. / The beam passes in bending.

### fixed-both-ends (deterministic)

> Beam fixed at both ends rather than simply supported, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### point-load-midspan (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m plus a 20 kN point load at midspan, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### router-paraphrase-grounded (deterministic)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- route log: `plan route: model (no workflow matches the goal exactly)`
- answer: Result for: Beam, simply supported, 8 metres long, carrying 10 kN per metre. / - background: Relevant project material: [Memory and context strategy], [Event bus and routing keys], [Dashboard]. [background rev 1] / Verification: 0 passed, 0 failed, 0 unverified.

### router-paraphrase-grounded (model)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 80 kN*m [moment_knm rev 1]. / Bending stress: 177.778 MPa [stress_mpa rev 2]. / Utilization: 1.07744 - [utilization rev 3]. / The beam FAILS in bending: the stress exceeds the allowable stress.

### router-value-not-in-text (model)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 9, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 101.25 kN*m [moment_knm rev 1]. / Bending stress: 225 MPa [stress_mpa rev 2]. / Utilization: 1.36364 - [utilization rev 3]. / The beam FAILS in bending: the stress exceeds the allowable stress.

### router-other-unit (model)

> Beam, simply supported, 8000 mm long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 80 kN*m [moment_knm rev 1]. / Bending stress: 177.778 MPa [stress_mpa rev 2]. / Utilization: 1.07744 - [utilization rev 3]. / The beam FAILS in bending: the stress exceeds the allowable stress.

### router-missing-plus-conflict (model)

> Not the simply supported beam case: it is a cantilever, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 80 kN*m [moment_knm rev 1]. / Bending stress: 177.778 MPa [stress_mpa rev 2]. / Utilization: 1.07744 - [utilization rev 3]. / The beam FAILS in bending: the stress exceeds the allowable stress.

### router-picks-for-unrecognised-cantilever (model)

> Cantilever beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: script-router (picked by the router model)`
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

