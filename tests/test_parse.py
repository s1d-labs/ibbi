"""Parsing tests on saved ibbi.gov.in pages (from Common Crawl, Aug 2026): fast, no network. Add a saved page for every layout."""
from pathlib import Path

import crawl

PAGES = Path(__file__).parent / "pages"


def page(name):
    return (PAGES / name).read_text(encoding="utf-8")


def test_debtor_list_gives_fifty_debtors_keyed_by_cin():
    rows = crawl.parse_debtor_list(page("debtor-list.html"))
    assert len(rows) == 50 and len({d["cin"] for d in rows}) == 50
    assert rows[0] == {"cin": "U40102TN2009PTC073252", "name": "JEPPIAAR POWER CORPORATION PRIVATE LIMITED",
                       "professional": "Mr. S.R. Shriraam Shekher", "process": "Liquidation", "latest_claim_date": "2062-03-26",
                       "claims_url": "https://ibbi.gov.in/claims/front-claim-details/2521"}
    assert {d["process"] for d in rows} == {"CIRP", "Liquidation"}
    assert "AAD1074" in {d["cin"] for d in rows}                    # LLPs are listed by LLPIN


def test_inner_process_gives_each_process_with_its_commencement_date():
    d = crawl.parse_inner(page("inner-process-two-processes.html"))
    assert d["cin"] == "U17200GJ2013PTC073653" and d["name"] == "L.G. FIBRE PRIVATE LIMITED"
    assert d["process_initiated"] == "LIQUIDATOR" and d["applicant"] == "Raj Radhe Finance Limited"
    assert [p["icd"] for p in d["processes"]] == ["2023-12-21", "2020-01-15"]
    assert d["processes"][0]["professionals"][0] == {"name": "NIHARIKA MAHESHWARI", "role": "Liquidator",
                                                     "registration_no": "IBBI/IPA-001/IP-P-02725/2022-2023/14157"}
    assert [p["role"] for p in d["processes"][1]["professionals"]] == ["IRP"]


def test_inner_process_before_ibbi_approves_the_assignment():
    assert crawl.parse_inner(page("inner-process-not-approved.html")) == {"assignment_not_approved": True, "processes": []}


def test_debtor_announcements():
    rows = crawl.parse_debtor_announcements(page("pub-process.html"))
    assert [(r["date"], r["type"]) for r in rows] == [("2025-06-27", "Public Announcement of Liquidation Process"),
                                                     ("2023-07-24", "Public Announcement of Corporate Insolvency Resolution Process")]
    assert rows[0]["pdf"].startswith("https://ibbi.gov.in/uploads/announcement/") and "//uploads" not in rows[0]["pdf"]
    assert rows[0]["last_date_of_submission"] == "2025-07-24" and rows[0]["professional"] == "Goutam Mukherjee"


def test_debtor_without_announcements_is_empty_not_missing():
    assert crawl.parse_debtor_announcements(page("pub-process-none.html")) == []


def test_orders_carry_the_outcome_in_remarks():
    rows = crawl.parse_orders(page("order-process.html"))
    assert [(r["date"], r["court"], r["remarks"]) for r in rows] == [("2024-10-25", "NCLT", "Approval of Resolution Plan"),
                                                                    ("2023-11-21", "NCLT", "ADMITTED")]
    assert rows[0]["bench"] == "Mumbai Bench" and not rows[0]["subject"].endswith("KB)")
    assert rows[0]["pdf"] == "https://ibbi.gov.in/uploads/order/a75f8c85927a51cc78fa644c36aaf60a.pdf"


def test_announcement_list():
    rows = crawl.parse_announcements(page("announcements-asc.html"))
    assert len(rows) == 20 and len({rid for rid, _ in rows}) == 20
    rid, a = rows[0]
    assert a["type"] == "Public Announcement of Liquidation Process" and a["corporate_debtor"] == "BUTTON INDUSTRIES PRIVATE LIMITED"
    assert a["date"] is None                                        # the site's 01-01-1970 placeholder
    assert rid == crawl.parse_announcements(page("announcements-asc.html"))[0][0]    # stable across runs
    [(_, b)] = crawl.parse_announcements(page("announcements-search.html"))
    assert (b["date"], b["last_date_of_submission"], b["corporate_debtor"]) == ("2019-12-19", "2020-01-02", "Three C Homes Pvt. Ltd.")


def test_old_announcements_keep_their_unquoted_pdf_links():
    rows = crawl.parse_announcements(page("announcements-old-unquoted.html"))
    assert len(rows) == 20 and len({rid for rid, _ in rows}) == 20 and len({a["pdf"] for _, a in rows}) == 20
    a = rows[1][1]
    assert a["corporate_debtor"] == "SRS Miditech Ltd." and a["date"] == "2018-11-15"
    assert a["pdf"] == "https://ibbi.gov.in/webadmin/pdf/announcement/2018/Nov/Form A- SRS Meditech_2018-11-27 11:17:10.pdf"


def test_dates():
    assert crawl.iso_date("18-Dec-2024") == "2024-12-18"
    assert crawl.iso_date("17 May, 2018") == "2018-05-17"
    assert crawl.iso_date("14th September, 2026") == "2026-09-14"
    assert crawl.iso_date(" N/E ") is None and crawl.iso_date("") is None
    assert crawl.iso_date("sometime") == "sometime"


def test_other_pages_give_none():
    empty = "<html><body>Service unavailable</body></html>"
    assert crawl.parse_debtor_list(empty) is None and crawl.parse_announcements(empty) is None
    assert crawl.parse_inner(empty) is None and crawl.parse_orders(empty) is None
    assert crawl.parse_debtor_list(page("announcements-asc.html")) is None


def test_doc_links_with_html_escapes_are_decoded():
    a = crawl.soup_of("""<a href="javascript:void(0)" onclick="javascript:newwindow1('https://ibbi.gov.in//webadmin/pdf/order/2019/Feb/"""
                      """14th Feb 2019 in the matter of C &amp;amp; C Construction Ltd._2019-02-21 15:58:22.pdf');">x</a>""").a
    assert crawl.doc_url(a) == ("https://ibbi.gov.in/webadmin/pdf/order/2019/Feb/"
                                "14th Feb 2019 in the matter of C & C Construction Ltd._2019-02-21 15:58:22.pdf")


def test_text_escaped_twice_in_the_source_is_decoded():
    assert crawl.clean(crawl.soup_of("<td>SHYAMA IRON &amp;amp; ALLOYS PRIVATE LIMITED</td>").td) == "SHYAMA IRON & ALLOYS PRIVATE LIMITED"
