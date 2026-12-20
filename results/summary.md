# SignalFire results summary

**Headline:** On the Kerala test split (1,582 messages, 189 true P1) the locked SignalFire pipeline (arm A) reaches P1 recall **0.857 (162/189)** and puts **0.868 (164/189)** of true P1 on the board at 0.223 board load (353/1582) and 0.475 P1 precision for an estimated $1.14 per 1,000 messages; on the 600-message subset shared with Claude-only arm B it matches B on P1 on board (0.893, 67/75) with higher recall (0.893 vs 0.853) and lower board load (0.233 vs 0.267).

Cost figures are estimates from public list prices (`bench/prices.json`), including published cached-input rates. Single-pass arms B and C use routing rule (a) at threshold 0.6.

## Same-subset comparison (600 messages, seed 42)

| arm | method | n | P1 recall | P1 on board | board load | P1 precision | errors | p50 ms | p95 ms | est. $/1k | Claude share |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | full pipeline (cat-v2, 0.6, rule a, reviewer on) | 600 | 0.893 (67/75) | 0.893 (67/75) | 0.233 | 0.486 | 0 | 1353 | 4127 | 1.103 | 8.2% |
| B | Claude Sonnet 5.5 only, Message Batches API, prompt caching | 600 | 0.853 (64/75) | 0.893 (67/75) | 0.267 | 0.512 | 0 | 156104 | 156104 | 2.085 | 100.0% |
| C | deepseek-v4p1-flash-1214-ultrafast pinned, one pass | 600 | 0.880 (66/75) | 0.880 (66/75) | 0.228 | 0.489 | 0 | 1224 | 1933 | 0.619 | 0.0% |
| D | arm A without the Claude reviewer | 600 | 0.893 (67/75) | 0.893 (67/75) | 0.228 | 0.489 | 0 | 1353 | 3320 | 0.866 | 0.0% |

Arm B on this subset is the 600-message sample itself; A, C and D are filtered from their full-test runs to the same 600 message ids.
Arm B's p50/p95 is batch turnaround, not per-message latency.

## Full-test arm A (1,582 messages, 189 true P1)

| arm | method | n | P1 recall | P1 on board | board load | P1 precision | errors | p50 ms | p95 ms | est. $/1k | Claude share |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | full pipeline (locked config) | 1582 | 0.857 (162/189) | 0.868 (164/189) | 0.223 | 0.475 | 0 | 1334 | 4051 | 1.138 | 8.2% |
| D | arm A without the Claude reviewer | 1582 | 0.841 (159/189) | 0.847 (160/189) | 0.212 | 0.477 | 0 | 1334 | 3277 | 0.892 | 0.0% |

Claude reviewer in arm A: 188 calls, estimated $0.3885, changed the category on 19 messages, fixed 3 true P1 and lost 0.

## Cost and latency notes

- **Real-time Claude (50 messages from the 600, seed 7, Messages API, prompt caching):** median latency **1360 ms**, p95 **3330 ms**; avg 196 uncached + 4153 cached input tokens and 137 output tokens per call; estimated cost **$2.393 per 1,000** at standard list prices ($0.12 for the 50 calls). One call wrote the 4,238-token prefix cache; the rest read it.
- **Arm B at standard (non-batch) prices:** **$2.085 per 1,000** — the benchmark estimate already uses standard list prices and does not apply the 50% batch discount, so the billed batch cost is about $1.043 per 1,000, in exchange for batch turnaround (156 s here) instead of ~1360 ms median real-time latency.
- **Arm A** costs $1.138 per 1,000 (Claude reviewer $0.246 of that) with median 1334 ms / p95 4051 ms; the reviewer adds about 774 ms at p95.
- Fireworks cached-input tokens are billed at the published Standard cached-input rate (DeepSeek V4.1 Flash 1214 Ultra-fast $0.0075, Kimi K3.1 Pro Ultra-fast $0.50, GLM 5.3 $0.26 per 1M tokens; https://docs.fireworks.ai/serverless/pricing, checked 2026-12-20); prompt caching is automatic with no write fee. Anthropic cache reads/writes use the published cache rates.

## Second disaster: Cyclone Idai 2019 (generalization)

Event choice: `srilanka_floods_2017` test has only 16 P1 posts (under the 40-post floor), so the South Asian flood or cyclone event with the most P1 posts in test is `cyclone_idai_2019` (779 test posts, 118 true P1). The same locked pipeline (arm A: prompt `cat-v2`, threshold 0.6, routing rule (a), Claude reviewer on) and DeepSeek alone (arm C: `deepseek-v4p1-flash-1214-ultrafast`, one pass) ran on the whole test split, with no tuning, prompt changes or new few-shot examples. Cost figures are estimates from public list prices (`bench/prices.json`).

| arm | method | n | P1 recall | P1 on board | board load | P1 precision | errors | p50 ms | p95 ms | est. $/1k | Claude share |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | full pipeline (locked config) | 779 | 0.890 (105/118) | 0.898 (106/118) | 0.282 | 0.491 | 0 | 1273 | 3634 | 1.084 | 7.7% |
| C | deepseek-v4p1-flash-1214-ultrafast pinned, one pass | 779 | 0.890 (105/118) | 0.890 (105/118) | 0.263 | 0.517 | 0 | 1097 | 1786 | 0.538 | 0.0% |

Arm A: 1,173 calls (1,083 served by `deepseek-v4p1-flash-1214-ultrafast`, 90 by `claude-sonnet-5-5`); the Claude reviewer changed the category on 3 posts, fixed 0 true P1 and lost 0. Arm C: 779 calls, all served by `deepseek-v4p1-flash-1214-ultrafast`. Full details in `results/generalization.json`; per-message run files are git-ignored.

## Urgent test posts that did not reach the board in arm A (25)

These are true P1 test messages routed to store in arm A (not used for tuning). `reviewer` marks posts that also went through the Claude reviewer, which agreed with the non-P1 answer.

### Request vs relief-effort confusion (7)

| id | excerpt | true label | predicted | conf | reviewer | note |
|---|---|---|---|---|---|---|
| 1030399819326607361 | All of us are inundated by calls from people concerned about the #KeralaFloods, particularly conveyi... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.60 | yes | Announces a 24x7 SOS helpline; model reads it as a service provided. |
| 1030416237703000065 | #KeralaSOS #KeralaFloods #Thiruvalla Medical Mission hospital is opening for all the flood victims. ... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.85 | yes | Hospital opens to flood victims with food/medicines and a contact; read as relief effort. |
| 1030729915723730944 | IMA Kochi has launched a call system to cater to the people with medical needs. Number is 9946992995... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.80 | yes | IMA Kochi medical-needs call system with a number; read as relief effort. |
| 1030756810318209024 | 18/08/18 03.26PM 120 loafs of Bread and 50 chapathis available Food Collection Point: Girinagar, Kad... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.75 | yes | Bread and chapathis available at a food collection point with contacts; read as supply offer. |
| 1031239958105796608 | 1000 ready to eat food packets available to distribute in #Ernakulam. Any camps in need of food kind... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.85 | yes | 1000 food packets available, camps in need told to contact; read as donation offer. |
| 1031251130309795840 | Guys theres leftover food at Koonamavu and Vytilla. Please reach out to 9995218995 if you know of an... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.80 | yes | Leftover food available, shelters told to reach out; read as donation offer. |
| 1031262822775156736 | Register you Requirements here Demand or Supply !! Everything will be consolidated and Distributed. ... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.70 | yes | Demand/supply registration portal; possibly_urgent but confidence 0.7; reviewer agreed. |

### Possible label noise (16)

| id | excerpt | true label | predicted | conf | reviewer | note |
|---|---|---|---|---|---|---|
| 1030405410920878082 | 7. has provided 1,20,000 water bottles. Another 1,20,000 bottles are ready to be despatched. It is a... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.90 | no | Reports water bottles already provided and a water train en route; gold RUN conflicts with the relief-effort rule. |
| 1030717915899813889 | Priorities of the boy Narendras government : ◙ ₹100cr for #KeralaFloods that has displaced millions ... | injured_or_dead_people | not_humanitarian | 0.72 | no | Political comparison of flood aid vs language funding; death toll is incidental. |
| 1030767349836656640 | please do not spread hate if you dont have the mind to help us or least comfort us..#keralafloods..i... | requests_or_urgent_needs | sympathy_and_support | 0.60 | yes | Emotional plea against hate, no concrete need; reads as sympathy. |
| 1031127204346773504 | In Uttrakhand flood where 8000 people dead we demanded answers from state Government, when flood kil... | injured_or_dead_people | not_humanitarian | 0.82 | no | Political commentary comparing past flood responses; deaths are historical. |
| 1031264540787269632 | #KeralaFloods2018 #OPRAHAT Medical Officer & much needed supply of relief materials including medici... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.90 | no | Reports a medical officer and supplies being rushed to camps; gold RUN vs relief-effort reading. |
| 1031517226858246144 | Go to to share your location and get help seamlessly. You can request food, water, shelter, clothes ... | requests_or_urgent_needs | caution_and_advice | 0.78 | no | Points people to a portal to request help; reads as guidance, not a request. |
| 1031574032368381952 | Ὄ6 Uttarakhand Floods (2013) Death Toll : 5748 Central Aid to Uttarakhand : 1000 Crore Kerala Aid to... | injured_or_dead_people | not_humanitarian | 0.78 | no | Political comparison of 2013 Uttarakhand death toll and aid; not current Kerala deaths. |
| 1031805023758348289 | Update #KeralaFloodRelief HelpAges Mysore Mobile Medicare is conducting emergency health camps in Po... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.90 | yes | Reports emergency health camps already running; gold RUN vs relief-effort reading. |
| 1032102888707903488 | Relief material for #KeralaFloods affected persons include food packets, milk powder, blankets, beds... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.85 | no | Lists relief materials being provided as requested by officials; gold RUN vs relief-effort reading. |
| 1032257313455964160 | Tamil Nadu as well as Andaman and Nicobar Islands, killing more than 12,000 people and displacing 6 ... | injured_or_dead_people | other_relevant_information | 0.65 | no | 2004 tsunami history and disaster-aid policy; deaths not from this disaster. |
| 1032267888810446848 | Check the awesome efforts by #Patanjali #KeralaFloodRelief for medical help Thanks #KerlaFlood . | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.85 | no | Praises Patanjali's medical relief efforts; no request in the post. |
| 1032304195011923969 | New Vlog coming tomorrow!!! PLEASE, WE NEED YOUR HELP. #KeralaFloods #KeralaFlood #KeralaFloodRelief | requests_or_urgent_needs | not_humanitarian | 0.70 | no | Vlog promotion with 'we need your help'; no humanitarian request. |
| 1032634782356840449 | Kerala Flood Relief - Contacts If you know of anyone providing services like: Shelter Water Transpor... | requests_or_urgent_needs | other_relevant_information | 0.72 | no | Crowdsourced list of relief contacts ('please add here'); reads as other information. |
| 1032965783230369792 | W.r.t. Kutch earthquake, it was national-calamity with 26000+ died and humongous loss of property. #... | injured_or_dead_people | not_humanitarian | 0.78 | no | Opinion comparing past disasters (Kutch earthquake death toll); no current report. |
| 1033200239195222016 | Based on the emergency request of the Ernakulam Collectorates Disaster Response Team, #RF provided 7... | requests_or_urgent_needs | rescue_volunteering_or_donation_effort | 0.90 | yes | Reports 7,279 biscuit packets already provided; gold RUN vs relief-effort reading. |
| 1034686970843226112 | Actor, politician #NandamuriHarikrishna was killed in a road accident. His car hit the divider at An... | injured_or_dead_people | other_relevant_information | 0.65 | no | Actor killed in a road accident plus his earlier donation appeal; death not disaster-related. |

### Other (death-toll news inside sympathy posts) (2)

| id | excerpt | true label | predicted | conf | reviewer | note |
|---|---|---|---|---|---|---|
| 1030751605103251457 | I have received such heartbreaking news about the flood in Kerala in India that has already killed m... | injured_or_dead_people | sympathy_and_support | 0.85 | no | Condolences post that also reports more than 300 killed; read as sympathy. |
| 1031838683589046272 | In Kerala, where over 165 have died and lakhs have been displaced after the states worst flood in a ... | injured_or_dead_people | sympathy_and_support | 0.60 | yes | Death toll (165+ died) wrapped in a call for prayers; possibly_urgent, reviewer agreed. |

