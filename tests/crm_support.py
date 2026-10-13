"""Synthetic CRM fixtures that reproduce the mess in real exports (fictional names and numbers only)."""

PIPELINE_HEADER = "Deal ID,Deal Name,Company,Contact Email,Deal Owner,Deal Stage,Amount,Close Date,Create Date,Probability,Lead Source,Next Step,Last Activity"
PIPELINE_ROWS = [
    # id, name, company, email, owner, stage, amount, close, created, prob, source
    "1001,Acme new deal,Acme Ltd,buyer@acme.example,Priya Nair,qualification,,30/06/2026,2026-04-06,50%,Referral,call,25 September 2026",
    "1002,Acme top-up,ACME LTD,buyer@acme.example,priya nair,Closed Won,25k,12-Jul-26,2026-04-03,100%,Existing customer,,",
    "1003,Borealis Rollout,Borealis & Sons,x@borealis.example,P. Nair,proposal,tbc,12/23/2026,2026-07-19,0.5,Inbound,,",
    "1004,Cobalt WiFi,Cobalt Ltd,,Tom Ashby,Negotiation,20000,03/07/2026,2026-01-09,75%,Trade show,,",
    "1005,Cobalt WiFi,Cobalt Ltd,,Tom,Closed Lost,0,2026-12-30,2026-10-13,25%,Trade show,,",
    "1005,Different deal,Delta Co,,Tom Ashby,Won,0,02 May 2026,2026-02-21,100%,Partner,,",
    "1006,copy of Acme new deal,Acme Ltd,,S. Smith,Prospecting,5k,2026-01-10,2026-01-01,10%,,,",
    "1007,Echo,Echo Inc,,Sam Smith,On Hold,5000,2027-01-15,2026-05-01,,Referral,,",
    "1008,Foxtrot,Foxtrot GmbH,,Sue Smith,lost - price,25k,2026-03-01,2026-02-01,90%,Outbound,,",
    "1009,Golf,Golf plc,,Tom Ashby,Won,10000,2027-06-01,2026-03-01,100%,Outbound,,",
    "1010,Hotel,Hotel Co,,Tom Ashby,Prospecting,8000,2027-02-01,2026-09-01,,Partner,,",
]
PIPELINE_CSV = ("\n".join([PIPELINE_HEADER, *PIPELINE_ROWS]) + "\n").encode("utf-8")

TARGETS_HEADER = "Rep,Territory,Start date,Annual Target,Q1 Act,Q2 Act,Q3 Act,% to YTD target,Comm rate,Comm earned,Override,Notes"
TARGETS_ROWS = [
    "Alex Reed,North,10 October 2023,800000,200000,150000,250000,1.0,0.035,21000.00,manual adj -£450 (clawback),SECRET-HR-NOTE on PIP",
    "Blair Cox,South,19-Jul-22,600000,180000,120000,160000,0.7666666666667,3%,13000.00,,agreed verbally",
    "Casey Dunn (left Jun),East,12/02/2023,550000,120000,100000,,,0.03,,,commission owed? HR to confirm",
    "Team total,,,1950000,500000,370000,410000,,,,,",
]
TARGETS_CSV = ("\n".join([TARGETS_HEADER, *TARGETS_ROWS]) + "\n").encode("utf-8")
ACCELERATORS = [["Tier", "% attainment", "Rate"], ["Base", "0-100%", "3%"], ["Acc 1", "100-120%", "4.5%"], ["Acc 2", ">120", "6% (pending board approval)"]]
