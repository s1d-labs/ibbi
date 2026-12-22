"""fetch_docs: which links become downloads, and where they are saved."""
import fetch_docs


def test_links_with_semicolons_are_kept_and_empty_links_skipped():
    a = {"type": "Public Announcement of Liquidation Process", "corporate_debtor": "X Ltd", "date": None}
    jobs = fetch_docs.jobs([], [{**a, "pdf": "https://ibbi.gov.in/uploads/order/A_&amp;_B.pdf"},
                                {**a, "pdf": "https://ibbi.gov.in/"}, {**a, "pdf": "https://ibbi.gov.in/uploads/announcement/"}])
    assert [url for _, _, url in jobs] == ["https://ibbi.gov.in/uploads/order/A_&amp;_B.pdf"]


def test_saved_under_the_site_path():
    assert fetch_docs.local_path("order", "https://ibbi.gov.in/webadmin/pdf/order/2019/Feb/C & C Ltd; IA 1.pdf") == \
        "webadmin/pdf/order/2019/Feb/C & C Ltd; IA 1.pdf"
    assert fetch_docs.local_path("claims", "https://ibbi.gov.in/claims/front-claim-details/2521") == \
        "claims/front-claim-details/2521.html.gz"
