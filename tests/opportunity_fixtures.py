"""Fictional payloads in the shape each source really returns (checked live 2026-12-23), and a fake HTTP client."""

from __future__ import annotations

import copy
import html as h

ABOUT = "<p>Westbridge Test Bio is a genomics company changing medicine for everyone.</p>"


def gh_job(n, title, body, place="San Diego, CA", dept="Research", **kw):
    return {"id": n, "title": title, "absolute_url": f"https://job-boards.greenhouse.io/westbridge/jobs/{n}", "company_name": "Westbridge Test Bio",
            "location": {"name": place}, "updated_at": "2026-12-20T10:00:00-05:00", "first_published": "2026-12-01T10:00:00-05:00",
            "application_deadline": None, "departments": [{"name": dept}], "content": h.escape(ABOUT + body), **kw}


INTERN = ("<h3>The role</h3><p>You will build machine learning models that read single-cell data from cancer studies.</p>"
          "<h3>Requirements</h3><ul><li>Currently pursuing a Bachelor's or Master's degree in biology or computer science.</li><li>Python.</li>"
          "<li>Linear algebra.</li></ul><h3>Nice to have</h3><ul><li>PyTorch.</li></ul><p>Pay: $30 - $42 per hour.</p>")
SCIENTIST = ("<h3>The role</h3><p>You will lead genomics experiments in our genomics laboratory every week.</p><h3>Requirements</h3>"
             "<ul><li>PhD in molecular biology required.</li><li>5+ years of experience.</li><li>CRISPR and cell culture.</li></ul>")
GREENHOUSE = {"jobs": [gh_job(1, "Computational Biology Intern", INTERN, "Remote; San Diego, CA"), gh_job(2, "Senior Scientist, Genomics", SCIENTIST),
                       gh_job(3, "Accountant", "<p>Close the books each month with care.</p>", dept="Finance")]}
LEVER = [{"id": "aa-1", "text": "Machine Learning Engineer", "hostedUrl": "https://jobs.lever.co/cedar/aa-1", "createdAt": 1766000000000,
          "categories": {"location": "Fresno, CA", "allLocations": ["Fresno, CA"], "department": "Engineering", "commitment": "Full-time"},
          "workplaceType": "hybrid", "description": "<div>Build deep learning tools for drug discovery. Drug discovery is the aim.</div>",
          "lists": [{"text": "Requirements:", "content": "<li>Python and Docker</li><li>BS or equivalent experience in computer science</li>"}],
          "additional": "", "salaryRange": {"min": 150000, "max": 190000, "currency": "USD", "interval": "per-year-salary"}}]
ASHBY = {"jobs": [{"id": "bb-1", "title": "Research Associate", "department": "Lab", "team": "Biology", "employmentType": "FullTime", "location": "Boston, MA",
                   "secondaryLocations": [], "publishedAt": "2026-12-10T00:00:00.000+00:00", "isListed": True, "isRemote": False, "workplaceType": "OnSite",
                   "jobUrl": "https://jobs.ashbyhq.com/north/bb-1", "descriptionHtml": "<h3>Requirements</h3><ul><li>BS in biology required</li><li>PCR</li></ul>",
                   "compensation": {"scrapeableCompensationSalarySummary": "$70K - $85K"}},
                  {"id": "bb-2", "title": "Scientist", "isListed": False, "jobUrl": "https://jobs.ashbyhq.com/north/bb-2", "descriptionHtml": ""}]}


def grant(n, title, desc, close="03/05/2099", status="posted", who=("20", "06"), **kw):
    names = {"20": "Private institutions of higher education", "06": "Public and State controlled institutions of higher education",
             "21": "Individuals", "23": "Small businesses", "99": 'Unrestricted (i.e., open to any type of entity above)', "25": "Others"}
    row = {"id": str(n), "number": f"TEST-{n}", "title": title, "agencyCode": "HHS-NIH11", "agency": "National Institutes of Health",
           "openDate": "02/11/2026", "closeDate": close, "oppStatus": status, "docType": "forecast" if status == "forecasted" else "synopsis"}
    part = {"synopsisDesc": desc, "forecastDesc": desc, "applicantTypes": [{"id": w, "description": names[w]} for w in who], "awardCeiling": "250000", "awardFloor": "none",
            "estimatedFunding": "2500000", "applicantEligibilityDesc": "<p>Foreign organizations are not eligible.</p>",
            "fundingInstruments": [{"id": "G", "description": "Grant"}], "agencyName": "Pat Example\nGrantor", **kw}   # really a person at times
    return row, {"id": n, "opportunityTitle": title, "agencyDetails": {"agencyName": "National Institutes of Health"}, "synopsis" if status != "forecasted" else "forecast": part}


GRANTS = [grant(101, "Computational Genomics Research (R01 Clinical Trial Optional)", "<p>Supports computational genomics and machine learning.</p>"),
          grant(102, "Predoctoral Fellowship in Neuroscience (Parent F31)", "<p>Supports neuroscience training.</p>", who=("20",)),
          grant(103, "Open Science Prize for Individuals", "<p>Rewards open bioinformatics tools.</p>", who=("21", "23")),
          grant(104, "Future Brain Program", "<p>Neuroscience tools.</p>", close="", status="forecasted")]


def smart_job(n, name, level="internship", place=("Geneva", "", "ch"), text="<p>You will work on particle physics detectors.</p><p>Physics data analysis in Python.</p>", needs="<p>Currently enrolled in a Bachelor's degree in physics.</p>",
              more="<p>Job closing date: <strong>24.01.2027 at 23:59 CET.</strong></p>", pay=None, released="2026-12-20T10:00:00Z", remote=False):
    """(the row in the list, the whole posting), in the shape api.smartrecruiters.com returns."""
    full = ", ".join(x for x in (place[0], place[1], {"ch": "Switzerland", "us": "United States"}[place[2]]) if x)
    row = {"id": str(n), "name": name, "releasedDate": released, "location": {"city": place[0], "region": place[1], "country": place[2], "remote": remote, "hybrid": False, "fullLocation": full},
           "department": {"label": "EP"}, "function": {"label": "Research"}, "typeOfEmployment": {"label": "Full-time"}, "experienceLevel": {"id": level}}
    return row, {**row, "postingUrl": f"https://jobs.smartrecruiters.com/TestLab/{n}-x", "compensation": pay,
                 "jobAd": {"sections": {"companyDescription": {"text": "<p>We are a genomics and chemistry company.</p>"}, "jobDescription": {"text": text}, "qualifications": {"text": needs}, "additionalInformation": {"text": more}}}}


SMART = [smart_job(501, "Technical Student, Detector Physics", pay={"min": 3000, "max": 3400, "currency": "CHF", "period": "MONTHLY"}), smart_job(502, "Payroll Officer", "associate"),
         smart_job(503, "Lab Analyst", "entry_level", ("San Diego", "CA", "us"), "<p>Run HPLC assays for chemistry.</p><p>Chemistry records.</p>", "<p>Bachelor's degree in chemistry.</p>", "<p>Full time.</p>")]


class FakeHttp:
    """Answers the four sources from the payloads above. ``down`` names hosts that fail; ``calls`` records every request."""

    def __init__(self):
        self.greenhouse, self.lever, self.ashby = copy.deepcopy(GREENHOUSE), copy.deepcopy(LEVER), copy.deepcopy(ASHBY)
        self.grants, self.smart = copy.deepcopy(GRANTS), copy.deepcopy(SMART)
        self.down: set[str] = set()
        self.calls: list[str] = []

    def __call__(self, url, body=None):
        from gambit.opportunities.sources import SourceError
        self.calls.append(url)
        for host in self.down:
            if host in url:
                raise SourceError(f"{host} answered 503")
        if "greenhouse" in url:
            return self.greenhouse
        if "lever" in url:
            return self.lever
        if "ashby" in url:
            return self.ashby
        if "smartrecruiters" in url:
            if "/postings?" in url:
                at = int(url.split("offset=")[1].split("&")[0])
                return {"totalFound": len(self.smart), "content": [r for r, _ in self.smart][at:at + 2]}
            return next(d for r, d in self.smart if r["id"] == url.rsplit("/", 1)[1])
        if url.endswith("search2"):
            start = body["startRecordNum"]
            rows = [r for r, _ in self.grants]
            return {"errorcode": 0, "data": {"hitCount": len(rows), "oppHits": rows[start:start + body["rows"]]}}
        return {"errorcode": 0, "data": next(d for r, d in self.grants if r["id"] == str(body["opportunityId"]))}


DAY = "2026-12-23"


def freeze_day(monkeypatch, day=DAY):
    """The page's own "today". Without it these tests would start failing once the fixtures are a week old."""
    from gambit.web import discover_routes
    monkeypatch.setattr(discover_routes, "local_day", lambda: day)


BOARDS = (("greenhouse", "westbridge", "Westbridge Test Bio"), ("lever", "cedar", "Cedar Test Lab"), ("ashby", "north", "Northstar Test Institute"))


def build(path, http=None, today=DAY, sources=None):
    from gambit.opportunities import sync
    from gambit.opportunities.catalog import Catalog
    http = http or FakeHttp()
    cat = Catalog(path)
    return cat, sync.run(cat, http, today=today, boards=BOARDS, only=sources), http
