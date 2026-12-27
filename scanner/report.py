from __future__ import annotations
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether

PURPLE=colors.HexColor('#7C4DFF'); NAVY=colors.HexColor('#15172B'); MUTED=colors.HexColor('#68708A')
def create_pdf(path: str, scan_date: str, scanned: int, matches: list[dict], errors: list[str], *, nse: int=0, bse: int=0, near_matches: int=0, started: str="", completed: str="", status: str="COMPLETED", all_results: list[dict]|None=None, provider: str="TejHQ hybrid EOD"):
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Sub",parent=styles["Normal"],textColor=MUTED,fontSize=8,leading=11))
    styles.add(ParagraphStyle(name="Small",parent=styles["BodyText"],fontSize=7,leading=9))
    doc=SimpleDocTemplate(path,pagesize=A4,rightMargin=16*mm,leftMargin=16*mm,topMargin=15*mm,bottomMargin=15*mm,title=f"VCP Intelligence {scan_date}")
    story=[Paragraph("VCP INTELLIGENCE",ParagraphStyle("Brand",parent=styles["Title"],textColor=NAVY,fontSize=25,alignment=TA_CENTER,spaceAfter=4)),
      Paragraph(f"INDIAN EQUITY MARKET · DAILY RESEARCH BRIEF · {escape(scan_date)}",ParagraphStyle("Kicker",parent=styles["Sub"],alignment=TA_CENTER)),Spacer(1,9*mm)]
    summary=[["SCAN STATUS",status],["TOTAL SYMBOLS",str(scanned)],["NSE / BSE",f"{nse} / {bse}"],["FULL VCP MATCHES",str(len(matches))],["NEAR MATCHES (7–9/10)",str(near_matches)],["FAILED / DATA ISSUES",str(len(errors))]]
    t=Table(summary,colWidths=[65*mm,100*mm]); t.setStyle(TableStyle([("BACKGROUND",(0,0),(0,-1),NAVY),("TEXTCOLOR",(0,0),(0,-1),colors.white),("TEXTCOLOR",(1,0),(1,-1),NAVY),("BACKGROUND",(1,0),(1,-1),colors.HexColor('#F2F1FA')),("GRID",(0,0),(-1,-1),.3,colors.HexColor('#D9D9E5')),("PADDING",(0,0),(-1,-1),7)])); story += [t,Spacer(1,4*mm),Paragraph(f"Data provider: {escape(provider)}",styles["Sub"]),Paragraph(f"Started: {escape(started)} · Completed: {escape(completed)}",styles["Sub"]),Spacer(1,7*mm),Paragraph("Executive summary",styles["Heading2"]),Paragraph("The scanner evaluates the configured universe using the ten explicitly transcribed conditions. A match is a technical screen only; it is not confirmation of a breakout or a recommendation.",styles["BodyText"]),Spacer(1,5*mm),Paragraph("Qualified stocks",styles["Heading2"])]
    rows=[["Company / Symbol","Exchange","Close","Score"]]
    for m in matches: rows.append([escape(m.get("company_name") or m["symbol"])+" / "+escape(m["symbol"]),m["exchange"],f"{m.get('close',0):,.2f}",f"{m.get('passed',0)}/10"])
    if len(rows)==1: rows.append(["No full matches","—","—","0/10"])
    t=Table(rows,colWidths=[83*mm,24*mm,30*mm,22*mm],repeatRows=1); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.HexColor('#D5D8E2')),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor('#F6F5FA')]),("PADDING",(0,0),(-1,-1),6)])); story += [t,PageBreak()]
    for m in matches:
        block=[Paragraph(f"{escape(m.get('company_name') or m['symbol'])} ({escape(m['symbol'])} · {escape(m['exchange'])})",styles["Heading1"]),Paragraph(f"Close: {m.get('close','—')} · Data as of: {escape(str(m.get('as_of','—')))} · VCP score: {m.get('passed',0)}/10",styles["Sub"]),Spacer(1,3*mm),Paragraph("Ten-condition checklist",styles["Heading2"])]
        checks=m.get("conditions",{}); checkrows=[["Condition","Result"]]+[[escape(k.replace('_',' ')),"PASS" if v else "FAIL"] for k,v in checks.items()]
        ct=Table(checkrows,colWidths=[135*mm,24*mm]); ct.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),NAVY),("TEXTCOLOR",(0,0),(-1,0),colors.white),("TEXTCOLOR",(1,1),(1,-1),colors.HexColor('#16845B')),("GRID",(0,0),(-1,-1),.25,colors.HexColor('#D9D9E5')),("PADDING",(0,0),(-1,-1),4)])); block += [ct,Spacer(1,3*mm),Paragraph("Technical metrics",styles["Heading2"])]
        metrics=m.get("metrics",{}); metrictext=" · ".join(f"{escape(str(k))}: {float(v):.3f}" for k,v in metrics.items() if isinstance(v,(int,float))) or "Unavailable"
        block += [Paragraph(metrictext,styles["Small"]),Spacer(1,3*mm),Paragraph("News intelligence",styles["Heading2"])]
        research=m.get("research",{}); block += [Paragraph(escape(research.get("research_summary","Research unavailable.")),styles["BodyText"]),Paragraph(f"Classification: {escape(research.get('classification','INSUFFICIENT_DATA'))}",styles["Sub"])]
        for category in ["positive_developments","negative_developments","neutral_developments","potential_catalysts","risk_factors"]:
            vals=research.get(category,[])
            if vals: block.append(Paragraph(f"<b>{escape(category.replace('_',' ').title())}</b>: {escape('; '.join(map(str,vals)))}",styles["Small"]))
        if research.get("coverage_note"):
            block.append(Paragraph(escape(research["coverage_note"]),styles["Small"]))
        for evidence in research.get("evidence",[])[:12]:
            claim=escape(evidence.get("claim","")); url=evidence.get("url",""); pub=escape(str(evidence.get("publication_date") or "Publication date unavailable"))
            safe_url=escape(url).replace('"', "&quot;")
            link=f'<link href="{safe_url}">source</link>' if url.startswith("https://") else "source URL unavailable"
            block.append(Paragraph(f"Evidence: {claim} · {pub} · {link}",styles["Small"]))
        for article in research.get("news",[])[:10]:
            title=escape(article.get("title","Untitled")); url=article.get("url",""); pub=escape(str(article.get("published_at") or "Publication date unavailable"))
            safe_url=escape(url).replace('"', "&quot;")
            link=f'<link href="{safe_url}">source</link>' if url.startswith("https://") else "source URL unavailable"
            block.append(Paragraph(f"• {title} · {pub} · {link}",styles["Small"]))
        story += [KeepTogether(block),Spacer(1,8*mm)]
    if errors:
        story += [PageBreak(),Paragraph("Data quality and failures",styles["Heading1"])]
        for err in errors: story.append(Paragraph(escape(err),styles["Small"]))
    story += [Spacer(1,8*mm),Paragraph("Important disclosures",styles["Heading1"]),Paragraph("This report is informational and is not investment advice, a solicitation, or a recommendation to buy or sell securities. A 10/10 formula match is not breakout confirmation. TejHQ EOD data is not intraday. Historical adjusted prices and recent raw snapshots may differ around corporate actions; verify split, bonus, dividend and demerger adjustments before trading. BSE history begins 2024-07-08, so newly listed and thin-history securities may not satisfy the VCP lookback. Exchange symbol mappings require verification. Public-news research may be incomplete; absence of an item is not evidence that no event exists. Verify all source material and consult a registered investment adviser before making investment decisions.",styles["BodyText"])]
    doc.build(story)
