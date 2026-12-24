"""User-supplied demo snapshot, not live DMS/Tally information."""
from datetime import date
from apps.business_chatbot.business_chatbot_schemas import KnowledgeItem, KnowledgeSnapshot

DEMO_DEALER_ID = "tushi-motors"


def demo_snapshot() -> KnowledgeSnapshot:
    rows = [
        ("overview", "Owner overview and headline KPIs", """Tushi Motors, 7 outlets. November 2026 month-to-date as of 26 Nov. Cars sold 312, target 380. Dashboard reported average real profit per car INR 19,800 after discounts, interest and commissions. Unsold inventory 146 cars, stock interest INR 38,600 per day; 31 cars over 45 days cost INR 9,800/day. Paid Car Care Membership 1,240. Repeat repairs this week 9 (4 moved to senior technicians); open complaints 11 (3 overdue). Four pending discount requests. Average stock interest per sold car INR 8,700; average stock wait 36 days; 6 cars sold at a loss. Monthly total service visits across outlet rows 3,800; unique service customers and full-year lost-customer count not supplied. Data is sample, not live."""),
        ("outlets", "All seven outlets: sales, profit, stock and service comparison", """November 2026 month-to-date. Columns: outlet | cars sold | avg real profit/car INR | stock cars | stock interest/day INR | service visits | status.
Nexa Gajapati Nagar, Bhubaneswar | 58 | 26400 | 24 | 7200 | 640 | Good
Arena Khandagiri, Bhubaneswar | 71 | 18900 | 31 | 6900 | 910 | Stock high
Arena Buxibazar, Cuttack | 64 | 19400 | 26 | 5800 | 820 | Good
Nexa Khapuria, Cuttack | 39 | 24100 | 22 | 6400 | 470 | Good
Nexa Athagarh | 18 | 21600 | 12 | 3500 | 190 | Good
Arena Athagarh | 29 | 15200 | 14 | 3100 | 360 | Discounts high
Arena Panikoili | 33 | 12900 | 17 | 5700 | 410 | Profit low
Highest average profit/car: Nexa Gajapati Nagar INR 26,400; lowest Arena Panikoili INR 12,900. Highest volume Arena Khandagiri 71. Outlet rows sum to 312 sold, 146 stock, INR 38,600 daily interest and 3,800 service visits. Do not treat visits as distinct customers. Sales-weighted average of the seven outlet profit figures is about INR 20,224, different from the reported dashboard INR 19,800; report the discrepancy, not a reconciled figure."""),
        ("leakage", "Suspected revenue leakage in parts, cash, stock and accessories", """Last night's check flagged INR 54,300 potentially missing across 3 outlets. 14 suspected gaps in parts, cash, stock and accessories, 5 priority checks. No outlet names, department-wise amounts or individual reconciliation entries supplied. Suspected leakage, not confirmed loss. Recommend checking the five priority gaps against DMS/Tally records before concluding."""),
        ("stock", "Unsold inventory and aging stock interest", """Sample rate 0.9% per month on dealer cost. Total 146 unsold cars cost INR 38,600 daily; 31 older than 45 days cost INR 9,800 daily. Examples only (not complete list). Columns: car | outlet | days | interest so far INR | daily INR | margin left INR.
Ciaz Alpha grey | Nexa Khapuria | 74 | 26196 | 354 | 25804
Baleno Zeta blue | Nexa Gajapati Nagar | 61 | 15372 | 252 | 22628
Brezza ZXi red | Arena Khandagiri | 52 | 17940 | 345 | 28060
Dzire VXi white | Arena Panikoili | 38 | 8664 | 228 | 21336
Swift ZXi silver | Arena Buxibazar | 21 | 4914 | 234 | 27086
Ertiga VXi CNG white | Arena Athagarh | 9 | 2754 | 306 | 38246
Prioritize older cars, balancing interest and remaining profit. These six are examples, not all 146."""),
        ("sold_profit", "Real profit on sold cars: deal-level examples", """Real profit = margin minus discount minus stock interest plus insurance, bank loan and accessories earnings. Columns: car | outlet / salesperson | margin | discount | interest | insurance | loan | accessories | reported real profit (INR).
Brezza ZXi | Arena Khandagiri / Rohit S. | 46000 | 22000 | 6210 | 4800 | 5200 | 7600 | 35390
Ertiga VXi CNG | Arena Buxibazar / Pooja M. | 41000 | 15000 | 3672 | 4200 | 4900 | 6900 | 38328
Grand Vitara Zeta | Nexa Gajapati Nagar / Amit R. | 62000 | 30000 | 12168 | 6100 | 6800 | 9800 | 42532
Swift VXi | Arena Panikoili / Suresh N. | 30000 | 18000 | 7128 | 3500 | 4100 | 2600 | 15072
Baleno Alpha | Nexa Khapuria / Neha D. | 38000 | 25000 | 14964 | 3900 | 0 | 1800 | 3736
WagonR LXi | Arena Athagarh / Bikash P. | 21000 | 20000 | 7392 | 2400 | 0 | 0 | -3992
Only six sample sold deals; total loss-making cars this month reported as 6."""),
        ("discounts", "Pending discount approvals and remaining profit", """All four pending requests. Columns: car | outlet / salesperson / customer | requested discount | car margin | interest so far (days) | insurance+loan commission | accessories profit | reported profit left (INR).
Fronx Delta | Arena Khandagiri / Rohit S. / Sambit Das | 25000 | 38000 | 6468 (22) | 9800 | 7200 | 23532. Sample recommendation safe; alternative 15000.
Ciaz Alpha | Nexa Khapuria / Neha D. / Priya Mishra | 35000 | 52000 | 26196 (74) | 6400 | 3100 | 304. Risky, alternative 30000 would leave 5304 if other figures unchanged.
Swift ZXi | Arena Panikoili / Suresh N. / Kunal Sahu | 18000 | 32000 | 3555 (15) | 8100 | 5600 | 24145. Sample recommendation safe; alternative 15000.
Brezza ZXi | Arena Buxibazar / Pooja M. / Anil Behera | 28000 | 46000 | 13800 (40) | 4800 | 2400 | 11400. Sample recommendation conditional on dealer insurance and loan; alternative 24000. Chatbot cannot approve or reject."""),
        ("bonus", "Maruti November bonus targets, deadline and earned amounts", """Scheme closes 30 Nov 2026, dashboard shows 5 days left on 26 Nov. Possible INR 7.7 lakh; dashboard reported earned INR 2.6 lakh. Rows: total retail 312/380 (82%), INR 3.2 lakh, 68 more, about 14/day; Brezza 53/60 (88%), INR 1.4 lakh, 7 more; CNG 94/90 (100% displayed), INR 1.1 lakh earned; extended warranty 118/150 (79%), INR 0.9 lakh, 32 more; customer satisfaction score 891/880 (100% displayed), INR 1.1 lakh earned. Earned rows sum to INR 2.2 lakh, not the headline INR 2.6 lakh. All listed bonuses sum INR 7.7 lakh. Flag earned discrepancy, do not invent missing bonus. Remaining target achievement is not guaranteed."""),
        ("membership", "Membership, loyalty and inactive service customers / win-back", """Paid members 1,240. Five displayed examples of customers inactive for 9+ months (not full-year lost customers or total inactive count): Itishree Jena, Swift 2019, 11 months, 1240 points, high risk; Bikash Pradhan, Dzire 2018, 14 months, 860 points, high; Sunita Nayak, Baleno 2020, 10 months, 2150 points, medium; Rajat Mohanty, Ertiga 2019, 9 months, 430 points, medium; Pallavi Das, WagonR 2017, 16 months, 310 points, high. Membership win-back offers can show existing points. No annual churn denominator, exact lost count or membership revenue supplied. Inactive does not mean confirmed lost."""),
        ("reminders", "Automated outreach and insurance renewal status", """26 Nov 2026 sample outreach: service reminders 412 sent, 138 replied, 96 booked; insurance reminders 264 sent, 81 replied, 47 renewed; win-back offers 120 sent, 22 joined membership; voice reminders 86 calls, 51 answered, 29 booked. Insurance reminders at 45, 30, 15 and 7 days before expiry. Example renewals: Manas Ranjan Swain, Swift 2021, 28 Nov, quote seen; Ankita Sahoo, Baleno 2022, 29 Nov, no reply; Prakash Biswal, Dzire 2020, 30 Nov, no reply; Smruti Dash, Brezza 2023, 1 Dec, renewed. No live messaging/calling actions in owner chat."""),
        ("repairs", "Repeat repairs and workshop escalation", """9 repeat repairs this week, 4 moved to senior technicians. Repeat repair definition: returns within 30 days for same complaint. Four displayed examples: Ertiga OD 02 CK 1187, AC not cooling, 12 days ago, Manoj N., Arena Khandagiri; Swift OD 05 AF 9032, brake noise, 18 days ago, Ranjit P., Arena Buxibazar; Baleno OD 02 BQ 7710, left door rattle, 9 days ago, Manoj N., Nexa Gajapati Nagar; Dzire OD 04 G 2245, engine warning light, 24 days ago, Sanjay K., Arena Panikoili. These example rows suggest assigning senior technicians; do not assume they are the same four already escalated."""),
        ("complaints", "Open customer complaints and overdue resolution", """11 open complaints, 3 overdue (headline). Four examples only: Rajesh Sahu, car not ready on promised day, service manager, 3 days, overdue; Snigdha Mohapatra, asked twice for cost breakup, service advisor, 2 days, overdue; Abhishek Dash, car washed poorly, workshop head, 1 day, in progress; Sanjib Nanda, long wait at service desk, front office, today, new. Third overdue complaint not identified in supplied rows. Chatbot cannot mark resolved."""),
    ]
    return KnowledgeSnapshot(as_of=date(2026, 11, 26), dataset_type="DEMO", items=[KnowledgeItem(source_key=k, title=t, content=c) for k,t,c in rows])
