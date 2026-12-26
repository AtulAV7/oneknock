"""Identity normalisation. Every value here is made up (example.org, invented handles)."""
import pytest

from oneknock.identity import fingerprint, identify, norm_email, norm_linkedin, norm_name_org, norm_x


@pytest.mark.parametrize("raw, want", [
    ("Asha.Rao@Example.org", "asha.rao@example.org"),
    ("  asha.rao+news@example.org ", "asha.rao+news@example.org"),     # the tag stays: not Google
    ("a.rao@example.org", "a.rao@example.org"),                          # so do dots
    ("mailto:asha.rao@example.org?subject=hi", "asha.rao@example.org"),
    ("Asha Rao <asha.rao@example.org>", "asha.rao@example.org"),
    ("not.a.real.mailbox.for.oneknock.tests+x@googlemail.com", "notarealmailboxforoneknocktests@gmail.com"),
    ("notarealmailboxforoneknocktests@gmail.com", "notarealmailboxforoneknocktests@gmail.com"),
    ("not an email", None),
    ("asha@localhost", None),
])
def test_email(raw, want):
    assert norm_email(raw) == want


@pytest.mark.parametrize("raw, want", [
    ("https://www.linkedin.com/in/Asha-Rao-Example/", "asha-rao-example"),
    ("linkedin.com/in/asha-rao-example?utm_source=share", "asha-rao-example"),
    ("https://in.linkedin.com/in/asha-rao-example/details/experience", "asha-rao-example"),
    ("in/asha-rao-example", "asha-rao-example"),
    ("asha-rao-example", "asha-rao-example"),
    ("https://www.linkedin.com/company/example-health/", None),
    ("https://www.linkedin.com/search/results/people/?keywords=asha", None),
    ("Asha Rao", None),
])
def test_linkedin(raw, want):
    assert norm_linkedin(raw) == want


@pytest.mark.parametrize("raw, want", [
    ("@Example_Asha", "example_asha"),
    ("https://x.com/Example_Asha/status/123", "example_asha"),
    ("twitter.com/example_asha", "example_asha"),
    ("https://mobile.twitter.com/example_asha?s=20", "example_asha"),
    ("https://x.com/home", None),
    ("https://example.org/x.com/asha", None),
    ("way_too_long_for_a_handle", None),
])
def test_x(raw, want):
    assert norm_x(raw) == want


def test_name_org_ignores_order_titles_initials_and_legal_suffixes():
    a = norm_name_org("Dr. Asha K. Rao", "Example Health Pvt. Ltd.")
    assert a == norm_name_org("Rao, Asha", "example health")
    assert a == norm_name_org("ASHA RAO", "The Example Health Inc")
    assert a != norm_name_org("Asha Rao", "Another Clinic")


def test_name_org_needs_both_and_a_full_name():
    assert norm_name_org("Asha Rao", "") is None
    assert norm_name_org("Asha", "Example Health") is None


def test_name_org_folds_accents():
    assert norm_name_org("José Álvarez", "Clínica Ejemplo") == norm_name_org("Jose Alvarez", "Clinica Ejemplo")


def test_identify_reports_what_it_ignored_and_never_exposes_values_in_hints():
    aliases, ignored = identify({"email": "asha.rao@example.org", "linkedin": "nope nope", "x": "@example_asha",
                                 "name": "Asha Rao", "org": "Example Health"})
    assert [a.kind for a in aliases] == ["email", "email_loose", "x", "name_org"]
    assert [a.strong for a in aliases] == [True, False, True, False]
    assert ignored == ["linkedin"]
    for a in aliases:
        assert "asha.rao" not in a.hint and "example_asha" not in a.hint


def test_fingerprint_depends_on_kind_and_pepper():
    (a,), _ = identify({"x": "asha"})
    (b,), _ = identify({"linkedin": "asha"})
    assert fingerprint(a) != fingerprint(b)
    assert fingerprint(a) != fingerprint(a, "pepper")
    assert fingerprint(a, "pepper") == fingerprint(a, "pepper")


def test_an_overlong_identifier_is_ignored_not_worked_on():
    aliases, ignored = identify({"email": "<" * 300_000, "x": "@example_asha"})      # took minutes before
    assert [a.kind for a in aliases] == ["x"] and "email" in ignored


def test_what_a_spreadsheet_cell_leaves_around_an_address_is_not_part_of_it():
    """A trailing comma or full stop, brackets, quotes, a non-breaking or zero-width space: none of them can be part
    of the address, so none of them makes it a different person or an unusable one."""
    plain = norm_email("asha.rao@example.org")
    for written in ("asha.rao@example.org,", "asha.rao@example.org;", "asha.rao@example.org.", " asha.rao@example.org\u00a0",
                    "\u200basha.rao@example.org\ufeff", "<asha.rao@example.org>", "(asha.rao@example.org)",
                    '"asha.rao@example.org"', "'asha.rao@example.org'", "Asha Rao <Asha.Rao@Example.org>,",
                    "mailto:asha.rao@example.org?subject=hi", "asha.rao@example.org:"):
        assert norm_email(written) == plain, written
    # and nothing that could be a different mailbox is folded in
    for other in ("asharao@example.org", "asha.rao+x@example.org", "asha.rao@example.com", "o'asha.rao@example.org",
                  "asha.rao@example.org.uk", "'asha.rao@example.org"):
        assert norm_email(other) != plain, other
    for junk in ("asha.rao at example.org", "asha.rao@", "@example.org", "asha rao@example.org", ",", ""):
        assert norm_email(junk) is None, junk
