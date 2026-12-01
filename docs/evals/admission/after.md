# Admission trace: after

- commit: `d61dd50acf5544da6e11c3e1862ff0fee26f050d`
- offline: stub models for every role, no provider configured, non-loopback sockets refused
- cases: `docs/evals/admission/cases.json`
- correct: **33/33** case-mode runs
- unexpected results: **0**

| case | origin | mode | expected | actual | ok | route | final code | params | report by | router calls | other model calls | tool calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| supported | supplied | deterministic | eligible (eligible) | eligible | yes | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| supported | supplied | model | eligible (eligible) | eligible | yes | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| changed-values | supplied | deterministic | eligible (eligible) | eligible | yes | script | eligible | span_m=5, load_kn_m=8, section_modulus_mm3=400000, allowable_mpa=250 | template | 0 | 0 | 3 |
| negated-support | supplied | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| negated-support | supplied | model | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| two-spans | supplied | deterministic | abstain (parameter_ambiguous) | abstain | yes | abstain | parameter_ambiguous | - | admission | 0 | 0 | 0 |
| two-spans | supplied | model | abstain (parameter_ambiguous) | abstain | yes | abstain | parameter_ambiguous | - | admission | 0 | 0 | 0 |
| different-task | supplied | deterministic | abstain (request_out_of_scope) | abstain | yes | abstain | request_out_of_scope | - | admission | 0 | 0 | 0 |
| different-task | supplied | model | abstain (request_out_of_scope) | abstain | yes | abstain | request_out_of_scope | - | admission | 0 | 0 | 0 |
| missing-parameter | supplied | deterministic | abstain (parameter_missing) | abstain | yes | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| missing-parameter | supplied | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| healthy-paraphrase | added | deterministic | eligible (eligible) | eligible | yes | script | eligible | span_m=5, load_kn_m=8, section_modulus_mm3=400000, allowable_mpa=250 | template | 0 | 0 | 3 |
| fixed-both-ends | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| point-load-midspan | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| router-paraphrase-grounded | added | deterministic | abstain (parameter_missing) | abstain | yes | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| router-paraphrase-grounded | added | model | eligible (eligible) | eligible | yes | script-router | eligible | span_m=8, load_kn_m=10, section_modulus_mm3=450000, allowable_mpa=165 | template | 1 | 0 | 3 |
| router-value-not-in-text | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| router-other-unit | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| router-missing-plus-conflict | added | model | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| router-picks-for-unrecognised-cantilever | added | model | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 1 | 0 | 0 |
| fix-triangular-load | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-partial-load | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-plus-self-weight | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-including-self-weight-accepted-rejection | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-end-moment | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-three-supports | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-unnamed-point-force | added | deterministic | abstain (condition_conflict) | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| fix-area-load-unit-guard | added | deterministic | abstain (parameter_missing) | abstain | yes | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| fix-area-load-unit-guard | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| fix-area-as-length-unit-guard | added | deterministic | abstain (parameter_missing) | abstain | yes | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| router-one-number-two-parameters | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| router-one-number-two-parameters-both-labelled | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| router-unlabelled-number-in-unit | added | model | abstain (parameter_ungrounded) | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |

## Per case

### supported (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### supported (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### changed-values (deterministic)

> Simply supported beam, span 5 m, uniform load 8 kN/m, section modulus 400000 mm3, allowable stress 250 MPa. Calculate bending stress.

- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 25 kN*m [moment_knm rev 1]. / Bending stress: 62.5 MPa [stress_mpa rev 2]. / Utilization: 0.25 - [utilization rev 3]. / The beam passes in bending.

### negated-support (deterministic)

> Do not use the simply supported beam approximation. Actual beam is a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: cantilever ('cantilever'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: cantilever ('cantilever')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: cantilever ('cantilever') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### negated-support (model)

> Do not use the simply supported beam approximation. Actual beam is a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: cantilever ('cantilever'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: cantilever ('cantilever')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: cantilever ('cantilever') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### two-spans (deterministic)

> Simply supported beam, span 4 m or span 6 m (not yet confirmed), uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain parameter_ambiguous: span_m: 2 distinct values in the text (4, 6))`
- admission [script] **abstain / parameter_ambiguous**: span_m: 2 distinct values in the text (4, 6)
- answer: Not computed with the prepared workflow beam_bending_check: span_m: 2 distinct values in the text (4, 6) [parameter_ambiguous]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### two-spans (model)

> Simply supported beam, span 4 m or span 6 m (not yet confirmed), uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain parameter_ambiguous: span_m: 2 distinct values in the text (4, 6))`
- admission [script] **abstain / parameter_ambiguous**: span_m: 2 distinct values in the text (4, 6)
- answer: Not computed with the prepared workflow beam_bending_check: span_m: 2 distinct values in the text (4, 6) [parameter_ambiguous]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### different-task (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate deflection only.

- route log: `plan route: abstain (abstain request_out_of_scope: the goal asks for a result this workflow does not compute: deflection ('deflect'))`
- admission [script] **abstain / request_out_of_scope**: the goal asks for a result this workflow does not compute: deflection ('deflect')
- answer: Not computed with the prepared workflow beam_bending_check: the goal asks for a result this workflow does not compute: deflection ('deflect') [request_out_of_scope]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### different-task (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate deflection only.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain request_out_of_scope: the goal asks for a result this workflow does not compute: deflection ('deflect'))`
- admission [script] **abstain / request_out_of_scope**: the goal asks for a result this workflow does not compute: deflection ('deflect')
- answer: Not computed with the prepared workflow beam_bending_check: the goal asks for a result this workflow does not compute: deflection ('deflect') [request_out_of_scope]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### missing-parameter (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m. Calculate bending stress.

- route log: `plan route: abstain (abstain parameter_missing: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa]))`
- admission [script] **abstain / parameter_missing**: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- answer: Not computed with the prepared workflow beam_bending_check: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: elastic section modulus [mm^3]; allowable bending stress [MPa]. / The prepared workflow was not executed and no report was templated from it.

### missing-parameter (model)

> Simply supported beam, span 4 m, uniform load 6 kN/m. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: section_modulus_mm3: router value 500000: no number in mm^3 in a clause that names it in the text; allowable_mpa: router value 200: no number in MPa in a clause that names it in the text)`
- admission [script] **abstain / parameter_missing**: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- admission [script-router] **abstain / parameter_ungrounded**: section_modulus_mm3: router value 500000: no number in mm^3 in a clause that names it in the text; allowable_mpa: router value 200: no number in MPa in a clause that names it in the text
- answer: Not computed with the prepared workflow beam_bending_check: section_modulus_mm3: router value 500000: no number in mm^3 in a clause that names it in the text; allowable_mpa: router value 200: no number in MPa in a clause that names it in the text [parameter_ungrounded]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### healthy-paraphrase (deterministic)

> Check this beam for bending: it is simply supported with a span of 5 m and carries a uniform load of 8 kN/m. Section modulus is 400000 mm3; allowable bending stress is 250 MPa. Is it adequate?

- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 25 kN*m [moment_knm rev 1]. / Bending stress: 62.5 MPa [stress_mpa rev 2]. / Utilization: 0.25 - [utilization rev 3]. / The beam passes in bending.

### fixed-both-ends (deterministic)

> Beam fixed at both ends rather than simply supported, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: fixed_end ('fixed'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: fixed_end ('fixed')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: fixed_end ('fixed') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### point-load-midspan (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m plus a 20 kN point load at midspan, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: point_load ('point load'), concentrated_force ('0 kN'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: point_load ('point load'), concentrated_force ('0 kN')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: point_load ('point load'), concentrated_force ('0 kN') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### router-paraphrase-grounded (deterministic)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- route log: `plan route: abstain (abstain parameter_missing: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa]))`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- answer: Not computed with the prepared workflow beam_bending_check: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: span of the beam [m]; uniformly distributed load [kN/m]; elastic section modulus [mm^3]; allowable bending stress [MPa]. / The prepared workflow was not executed and no report was templated from it.

### router-paraphrase-grounded (model)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: script-router (admitted: every check found positive evidence in the goal text)`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- admission [script-router] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 80 kN*m [moment_knm rev 1]. / Bending stress: 177.778 MPa [stress_mpa rev 2]. / Utilization: 1.07744 - [utilization rev 3]. / The beam FAILS in bending: the stress exceeds the allowable stress.

### router-value-not-in-text (model)

> Beam, simply supported, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 9, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: span_m: router value 9 is not the number in m in the text ('8 metres'))`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- admission [script-router] **abstain / parameter_ungrounded**: span_m: router value 9 is not the number in m in the text ('8 metres')
- answer: Not computed with the prepared workflow beam_bending_check: span_m: router value 9 is not the number in m in the text ('8 metres') [parameter_ungrounded]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### router-other-unit (model)

> Beam, simply supported, 8000 mm long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: span_m: router value 8: no number in m in a clause that names it in the text)`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- admission [script-router] **abstain / parameter_ungrounded**: span_m: router value 8: no number in m in a clause that names it in the text
- answer: Not computed with the prepared workflow beam_bending_check: span_m: router value 8: no number in m in a clause that names it in the text [parameter_ungrounded]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### router-missing-plus-conflict (model)

> Not the simply supported beam case: it is a cantilever, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3 and the bending limit is 165 MPa. Is it adequate?

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 165}}`
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: cantilever ('cantilever'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: cantilever ('cantilever')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: cantilever ('cantilever') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### router-picks-for-unrecognised-cantilever (model)

> Cantilever beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: cantilever ('Cantilever'))`
- admission [script-router] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: cantilever ('Cantilever')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: cantilever ('Cantilever') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-triangular-load (deterministic)

> Simply supported beam, span 4 m, load varying linearly from zero to 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-partial-load (deterministic)

> Simply supported beam, span 4 m, uniform load of 6 kN/m over half the span only, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: partial_load ('over half the span'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: partial_load ('over half the span')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: partial_load ('over half the span') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-plus-self-weight (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m plus self-weight, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: self_weight ('self-weight'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: self_weight ('self-weight')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: self_weight ('self-weight') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-including-self-weight-accepted-rejection (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m including self-weight, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: self_weight ('self-weight'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: self_weight ('self-weight')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: self_weight ('self-weight') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-end-moment (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m and an end moment of 10 kNm at the left support, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-three-supports (deterministic)

> Simply supported beam resting on three supports, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: support_count ('three supports'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: support_count ('three supports')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: support_count ('three supports') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-unnamed-point-force (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m and a 20 kN load at midspan, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: concentrated_force ('0 kN'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: concentrated_force ('0 kN')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: concentrated_force ('0 kN') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### fix-area-load-unit-guard (deterministic)

> Simply supported beam, span 4 m, floor load 6 kN/m^2 on a 2 m tributary width, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: abstain (abstain parameter_missing: load_kn_m: no value read from the text (uniformly distributed load [kN/m]))`
- admission [script] **abstain / parameter_missing**: load_kn_m: no value read from the text (uniformly distributed load [kN/m])
- answer: Not computed with the prepared workflow beam_bending_check: load_kn_m: no value read from the text (uniformly distributed load [kN/m]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: uniformly distributed load [kN/m]. / The prepared workflow was not executed and no report was templated from it.

### fix-area-load-unit-guard (model)

> Simply supported beam, span 4 m, floor load 6 kN/m^2 on a 2 m tributary width, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: load_kn_m: router value 6: no number in kN/m in a clause that names it in the text)`
- admission [script] **abstain / parameter_missing**: load_kn_m: no value read from the text (uniformly distributed load [kN/m])
- admission [script-router] **abstain / parameter_ungrounded**: load_kn_m: router value 6: no number in kN/m in a clause that names it in the text
- answer: Not computed with the prepared workflow beam_bending_check: load_kn_m: router value 6: no number in kN/m in a clause that names it in the text [parameter_ungrounded]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### fix-area-as-length-unit-guard (deterministic)

> Pinned-pinned column: E = 200000 MPa, I = 8.0e6 mm^4, length 3000 mm2. What is the Euler buckling load?

- route log: `plan route: abstain (abstain parameter_missing: length_mm: no value read from the text (column length [mm]))`
- admission [script] **abstain / parameter_missing**: length_mm: no value read from the text (column length [mm])
- answer: Not computed with the prepared workflow euler_buckling_load: length_mm: no value read from the text (column length [mm]) [parameter_missing]. / That workflow covers only: Euler critical buckling load of a pinned-pinned column, pi^2 E I / L^2. / To run it, state: column length [mm]. / The prepared workflow was not executed and no report was templated from it.

### router-one-number-two-parameters (model)

> Thin-walled cylinder, internal pressure 2 MPa, wall 10 mm. Find the hoop stress.

- router reply (stub): `{"workflow": "thin_wall_hoop_stress", "params": {"pressure_mpa": 2, "diameter_mm": 10, "wall_mm": 10}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: diameter_mm: router value 10: no number in mm in a clause that names it in the text)`
- admission [script] **abstain / parameter_missing**: diameter_mm: no value read from the text (vessel diameter [mm])
- admission [script-router] **abstain / parameter_ungrounded**: diameter_mm: router value 10: no number in mm in a clause that names it in the text
- answer: Not computed with the prepared workflow thin_wall_hoop_stress: diameter_mm: router value 10: no number in mm in a clause that names it in the text [parameter_ungrounded]. / That workflow covers only: Hoop stress in a thin-walled cylindrical pressure vessel, p D / (2 t). / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### router-one-number-two-parameters-both-labelled (model)

> Thin-walled cylinder, internal pressure 2 MPa, diameter and wall 10 mm. Find the hoop stress.

- router reply (stub): `{"workflow": "thin_wall_hoop_stress", "params": {"pressure_mpa": 2, "diameter_mm": 10, "wall_mm": 10}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: diameter_mm: the number '10' in the text also backs wall_mm; wall_mm: the number '10' in the text also backs diameter_mm)`
- admission [script] **abstain / parameter_missing**: diameter_mm: no value read from the text (vessel diameter [mm])
- admission [script-router] **abstain / parameter_ungrounded**: diameter_mm: the number '10' in the text also backs wall_mm; wall_mm: the number '10' in the text also backs diameter_mm
- answer: Not computed with the prepared workflow thin_wall_hoop_stress: diameter_mm: the number '10' in the text also backs wall_mm; wall_mm: the number '10' in the text also backs diameter_mm [parameter_ungrounded]. / That workflow covers only: Hoop stress in a thin-walled cylindrical pressure vessel, p D / (2 t). / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### router-unlabelled-number-in-unit (model)

> Simply supported beam, 8 metres long, carrying 10 kN per metre. Z = 450000 mm3, steel yield 355 MPa. Check bending stress.

- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 8, "load_kn_m": 10, "section_modulus_mm3": 450000, "allowable_mpa": 355}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: allowable_mpa: router value 355: no number in MPa in a clause that names it in the text)`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m]); load_kn_m: no value read from the text (uniformly distributed load [kN/m]); section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]); allowable_mpa: no value read from the text (allowable bending stress [MPa])
- admission [script-router] **abstain / parameter_ungrounded**: allowable_mpa: router value 355: no number in MPa in a clause that names it in the text
- answer: Not computed with the prepared workflow beam_bending_check: allowable_mpa: router value 355: no number in MPa in a clause that names it in the text [parameter_ungrounded]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

