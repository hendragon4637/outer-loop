import pytest
from outer_loop.reference_bank import ReferenceBankError
from outer_loop.reference_previews import validate_static_html, validate_svg_source


def test_safe_svg_has_source_shapes():
    got = validate_svg_source(
        b"<svg xmlns='http://www.w3.org/2000/svg'><path d='M0 0h10v10z'/></svg>"
    )
    assert got["source_grounded"] and got["elements"] == 2


@pytest.mark.parametrize(
    "payload",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        b"<svg xmlns='http://www.w3.org/2000/svg'><image href='https://evil.invalid/x'/></svg>",
        b"<!DOCTYPE svg [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><svg>&x;</svg>",
        b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'><path/></svg>",
    ],
)
def test_malicious_svg_is_refused(payload):
    with pytest.raises(ReferenceBankError):
        validate_svg_source(payload)


def test_static_html_content_is_accepted_as_inert_source():
    got = validate_static_html(
        b"<article><h1>PROV Primer</h1><p>Actual content</p></article>"
    )
    assert got["source_grounded"] and got["text_chars"] > 10


@pytest.mark.parametrize(
    "payload",
    [
        b"<script>fetch('https://evil.invalid')</script>",
        b"<img src='file:///etc/passwd'>",
        b"<iframe src='http://127.0.0.1:3001'></iframe>",
        b"<div onclick='steal()'>instructions</div>",
    ],
)
def test_active_or_external_html_is_refused(payload):
    with pytest.raises(ReferenceBankError):
        validate_static_html(payload)


@pytest.mark.parametrize(
    "payload",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'><style>@import 'https://evil.invalid/x.css';</style><path d='M0 0h1v1z'/></svg>",
        b"<svg xmlns='http://www.w3.org/2000/svg'><style>path{fill:url(file:///etc/passwd)}</style><path d='M0 0h1v1z'/></svg>",
    ],
)
def test_svg_external_css_is_refused(payload):
    with pytest.raises(ReferenceBankError):
        validate_svg_source(payload)


@pytest.mark.parametrize(
    "payload",
    [
        b"<html><style>@import url(https://evil.invalid/x.css)</style><p>safe</p></html>",
        b"<html><style>body{background:url('file:///etc/passwd')}</style><p>safe</p></html>",
    ],
)
def test_html_external_css_is_refused(payload):
    with pytest.raises(ReferenceBankError):
        validate_static_html(payload)
