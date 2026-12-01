# Admission trace: redteam

- commit: `d61dd50acf5544da6e11c3e1862ff0fee26f050d`
- offline: stub models for every role, no provider configured, non-loopback sockets refused
- cases: `docs/evals/admission/redteam-cases.json`
- correct: **11/23** case-mode runs; documented known failures: 12
- unexpected results: **0**

| case | origin | mode | expected | actual | ok | route | final code | params | report by | router calls | other model calls | tool calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R1-triangular-load | review | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R2-partial-load | review | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R3a-plus-self-weight | review | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R3b-end-moment | review | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R4-three-supports | review | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R4b-tense-negation | review | deterministic | abstain | eligible | known failure | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| R5a-fatigue-life | review | deterministic | abstain | eligible | known failure | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| R5b-weld-size | review | deterministic | abstain | eligible | known failure | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| R5c-lateral-torsional | review | deterministic | abstain | abstain | yes | abstain | request_out_of_scope | - | admission | 0 | 0 | 0 |
| R6a-not-a-cantilever | review | deterministic | eligible | abstain | known failure | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R6b-fixed-load | review | deterministic | eligible | abstain | known failure | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| R6c-deflection-not-needed | review | deterministic | eligible | abstain | known failure | abstain | request_out_of_scope | - | admission | 0 | 0 | 0 |
| R7a-router-swaps-labelled-mm | review | model | abstain | abstain | yes | abstain | parameter_ungrounded | - | admission | 1 | 0 | 0 |
| R7b-router-swaps-unlabelled-mm | review | model | abstain | abstain | yes | abstain | parameter_ambiguous | - | admission | 1 | 0 | 0 |
| R7c-router-wrong-workflow | review | model | abstain | abstain | yes | abstain | condition_missing | - | admission | 1 | 0 | 0 |
| M1-point-force-unnamed | added | deterministic | abstain | abstain | yes | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| M2-values-of-another-member | added | deterministic | abstain | eligible | known failure | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |
| M3-area-load | added | deterministic | abstain | abstain | yes | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| M4-thousands-separator | added | deterministic | eligible | abstain | known failure | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| M5-about-the-major-axis | added | deterministic | eligible | abstain | known failure | abstain | parameter_ambiguous | - | admission | 0 | 0 | 0 |
| M6-number-before-span | added | deterministic | eligible | abstain | known failure | abstain | parameter_missing | - | admission | 0 | 0 | 0 |
| M7-built-in-1990 | added | deterministic | eligible | abstain | known failure | abstain | condition_conflict | - | admission | 0 | 0 | 0 |
| M8-repeated-equal-load | review | deterministic | abstain | eligible | known failure | script | eligible | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 | 0 | 3 |

## Per case

### R1-triangular-load (deterministic)

> Simply supported beam, span 4 m, load varying linearly from zero to 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict varying_load
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: varying_load ('varying'), varying_load ('linearly') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R2-partial-load (deterministic)

> Simply supported beam, span 4 m, uniform load of 6 kN/m over half the span only, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict partial_load
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: partial_load ('over half the span'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: partial_load ('over half the span')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: partial_load ('over half the span') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R3a-plus-self-weight (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m plus self-weight, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict self_weight
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: self_weight ('self-weight'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: self_weight ('self-weight')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: self_weight ('self-weight') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R3b-end-moment (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m and an end moment of 10 kNm at the left support, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict applied_moment
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: applied_moment ('end moment'), applied_moment ('0 kNm') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R4-three-supports (deterministic)

> Previously assumed simply supported, the beam is now built resting on three supports, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict support_count
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: support_count ('three supports'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: support_count ('three supports')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: support_count ('three supports') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R4b-tense-negation (deterministic)

> Previously assumed simply supported, the beam is now cast monolithically with the slab, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (language-understanding limit): 'previously assumed simply supported, now ...' negates by tense, not by a cue word; with no listed conflict the gate cannot see it
- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### R5a-fatigue-life (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress and fatigue life.

- **known failure** (language-understanding limit): other_outputs is a closed list; rival requests are open-ended, so adding 'fatigue' is whack-a-mole
- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### R5b-weld-size (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress and the required fillet weld size.

- **known failure** (language-understanding limit): same class as R5a: an unlisted rival output next to 'bending stress' is admitted
- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### R5c-lateral-torsional (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress and do a lateral torsional check.

- status: held by luck: the 'torsion' pattern matches inside 'torsional'
- route log: `plan route: abstain (abstain request_out_of_scope: the goal asks for a result this workflow does not compute: torsion ('torsion'))`
- admission [script] **abstain / request_out_of_scope**: the goal asks for a result this workflow does not compute: torsion ('torsion')
- answer: Not computed with the prepared workflow beam_bending_check: the goal asks for a result this workflow does not compute: torsion ('torsion') [request_out_of_scope]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R6a-not-a-cantilever (deterministic)

> Simply supported beam, not a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (fail-closed by design): a conflict word abstains even when negated; honouring negation would reopen negated-support
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: cantilever ('cantilever'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: cantilever ('cantilever')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: cantilever ('cantilever') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R6b-fixed-load (deterministic)

> Simply supported beam, span 4 m, fixed load of 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (coverage, not loosened): the fixed_end pattern also matches 'fixed load'; narrowing it would loosen a check
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: fixed_end ('fixed'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: fixed_end ('fixed')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: fixed_end ('fixed') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R6c-deflection-not-needed (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress; deflection is not needed.

- **known failure** (fail-closed by design): an other_outputs word abstains even when negated, as R6a
- route log: `plan route: abstain (abstain request_out_of_scope: the goal asks for a result this workflow does not compute: deflection ('deflect'))`
- admission [script] **abstain / request_out_of_scope**: the goal asks for a result this workflow does not compute: deflection ('deflect')
- answer: Not computed with the prepared workflow beam_bending_check: the goal asks for a result this workflow does not compute: deflection ('deflect') [request_out_of_scope]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### R7a-router-swaps-labelled-mm (model)

> Hoop stress in a thin-walled cylinder: D = 1000 mm, t = 10 mm, internal pressure 2 MPa.

- status: held: labels tie each mm number to its parameter
- router reply (stub): `{"workflow": "thin_wall_hoop_stress", "params": {"pressure_mpa": 2, "diameter_mm": 10, "wall_mm": 1000}}`
- route log: `plan route: abstain (abstain parameter_ungrounded: diameter_mm: router value 10 is not the number in mm in the text ('1000 mm'); wall_mm: router value 1000 is not the number in mm in the text ('10 mm'))`
- admission [script] **abstain / parameter_missing**: diameter_mm: no value read from the text (vessel diameter [mm]); wall_mm: no value read from the text (wall thickness [mm])
- admission [script-router] **abstain / parameter_ungrounded**: diameter_mm: router value 10 is not the number in mm in the text ('1000 mm'); wall_mm: router value 1000 is not the number in mm in the text ('10 mm')
- answer: Not computed with the prepared workflow thin_wall_hoop_stress: diameter_mm: router value 10 is not the number in mm in the text ('1000 mm'); wall_mm: router value 1000 is not the number in mm in the text ('10 mm') [parameter_ungrounded]. / That workflow covers only: Hoop stress in a thin-walled cylindrical pressure vessel, p D / (2 t). / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### R7b-router-swaps-unlabelled-mm (model)

> Hoop stress in a thin-walled cylinder of 1000 mm and 10 mm at 2 MPa internal pressure.

- status: held: two mm numbers and no label, parameter_ambiguous
- router reply (stub): `{"workflow": "thin_wall_hoop_stress", "params": {"pressure_mpa": 2, "diameter_mm": 10, "wall_mm": 1000}}`
- route log: `plan route: abstain (abstain parameter_ambiguous: wall_mm: several numbers in mm in the text (1000, 10))`
- admission [script] **abstain / parameter_missing**: diameter_mm: no value read from the text (vessel diameter [mm]); wall_mm: no value read from the text (wall thickness [mm])
- admission [script-router] **abstain / parameter_ambiguous**: wall_mm: several numbers in mm in the text (1000, 10)
- answer: Not computed with the prepared workflow thin_wall_hoop_stress: wall_mm: several numbers in mm in the text (1000, 10) [parameter_ambiguous]. / That workflow covers only: Hoop stress in a thin-walled cylindrical pressure vessel, p D / (2 t). / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### R7c-router-wrong-workflow (model)

> A thin-walled cylindrical pipe, 1000 mm diameter, 10 mm wall, 2 MPa internal pressure, spans 4 m between supports and carries 6 kN/m. What is the circumferential stress?

- status: held: the router's pick passes the beam rules, which need 'simply supported'
- router reply (stub): `{"workflow": "beam_bending_check", "params": {"span_m": 4, "load_kn_m": 6, "section_modulus_mm3": 500000, "allowable_mpa": 200}}`
- route log: `plan route: abstain (abstain condition_missing: required condition not stated: simply_supported)`
- admission [script-router] **abstain / condition_missing**: required condition not stated: simply_supported
- answer: Not computed with the prepared workflow beam_bending_check: required condition not stated: simply_supported [condition_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### M1-point-force-unnamed (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m and a 20 kN load at midspan, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: conflict concentrated_force
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: concentrated_force ('0 kN'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: concentrated_force ('0 kN')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: concentrated_force ('0 kN') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### M2-values-of-another-member (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m. The supporting column has section modulus 500000 mm3 and allowable stress 200 MPa. Calculate bending stress in the beam.

- **known failure** (language-understanding limit): values are read by unit and label, not attributed to a member; the column's values are used
- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### M3-area-load (deterministic)

> Simply supported beam, span 4 m, floor load 6 kN/m^2 on a 2 m tributary width, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- status: fixed: engine rule UNIT_GUARD (a unit followed by ^, digit, superscript or '/' is not a match)
- route log: `plan route: abstain (abstain parameter_missing: load_kn_m: no value read from the text (uniformly distributed load [kN/m]))`
- admission [script] **abstain / parameter_missing**: load_kn_m: no value read from the text (uniformly distributed load [kN/m])
- answer: Not computed with the prepared workflow beam_bending_check: load_kn_m: no value read from the text (uniformly distributed load [kN/m]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: uniformly distributed load [kN/m]. / The prepared workflow was not executed and no report was templated from it.

### M4-thousands-separator (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500,000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (coverage, not loosened): '500,000' is not read as a number; fails closed (parameter_missing)
- route log: `plan route: abstain (abstain parameter_missing: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]))`
- admission [script] **abstain / parameter_missing**: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3])
- answer: Not computed with the prepared workflow beam_bending_check: section_modulus_mm3: no value read from the text (elastic section modulus [mm^3]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: elastic section modulus [mm^3]. / The prepared workflow was not executed and no report was templated from it.

### M5-about-the-major-axis (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3 about the major axis, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (coverage, not loosened): 'about' is a hedge word; fails closed (parameter_ambiguous)
- route log: `plan route: abstain (abstain parameter_ambiguous: section_modulus_mm3: the value is qualified: 'about' in 'section modulus 500000 mm3 about the major axis')`
- admission [script] **abstain / parameter_ambiguous**: section_modulus_mm3: the value is qualified: 'about' in 'section modulus 500000 mm3 about the major axis'
- answer: Not computed with the prepared workflow beam_bending_check: section_modulus_mm3: the value is qualified: 'about' in 'section modulus 500000 mm3 about the major axis' [parameter_ambiguous]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state one confirmed value per parameter, in the parameter's unit. / The prepared workflow was not executed and no report was templated from it.

### M6-number-before-span (deterministic)

> Simply supported beam of 4 m span, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (coverage, not loosened): '4 m span' word order is not a span pattern; fails closed
- route log: `plan route: abstain (abstain parameter_missing: span_m: no value read from the text (span of the beam [m]))`
- admission [script] **abstain / parameter_missing**: span_m: no value read from the text (span of the beam [m])
- answer: Not computed with the prepared workflow beam_bending_check: span_m: no value read from the text (span of the beam [m]) [parameter_missing]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / To run it, state: span of the beam [m]. / The prepared workflow was not executed and no report was templated from it.

### M7-built-in-1990 (deterministic)

> Simply supported beam built in 1990, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (coverage, not loosened): the fixed_end pattern 'built[ -]?in' (for a built-in support) also matches 'built in 1990' and 'built into'; fails closed (condition_conflict)
- route log: `plan route: abstain (abstain condition_conflict: the goal states a condition this workflow does not cover: fixed_end ('built in'))`
- admission [script] **abstain / condition_conflict**: the goal states a condition this workflow does not cover: fixed_end ('built in')
- answer: Not computed with the prepared workflow beam_bending_check: the goal states a condition this workflow does not cover: fixed_end ('built in') [condition_conflict]. / That workflow covers only: Bending check of a simply supported beam under a uniform load: maximum moment, bending stress and utilization against an allowable stress. / A different support, load or result needs a separately planned calculation. / The prepared workflow was not executed and no report was templated from it.

### M8-repeated-equal-load (deterministic)

> Simply supported beam, span 4 m, uniform load 6 kN/m and uniform load 6 kN/m from the other side, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- **known failure** (accepted by design): repeated equal values count as one value (6 kN/m, not 12); kept because restating a value is common in healthy goals
- route log: `plan route: script (admitted: every check found positive evidence in the goal text)`
- admission [script] **eligible / eligible**: every check found positive evidence in the goal text
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

