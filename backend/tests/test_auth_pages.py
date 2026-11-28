"""Отворање сметка и влез, преку страниците.

Нема лозинки и нема корисничко име. Адресата е сè: со неа се отвора
сметката, се потврдува со линк - еднаш - и потоа се влегува, без пошта.
Најавата не е услов за ништо: без сметка страницата и натаму ги покажува
сите денешни попусти.

Поштата не е наместена во тестовите, па страницата „Провери ја поштата" го
прикажува линкот. Истото важи и на машина за развој; на production празен
SMTP воопшто не дозволува стартување.
"""

from __future__ import annotations

import re

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.db

POSTA = "testko@primer.mk"
IME = "testko"  # делот пред „@" - така се обраќаме на екран

# Линкот е апсолутен (носи PUBLIC_URL), а тест клиентот бара патека.
TOKEN = re.compile(r'href="[^"]*/vlez\?t=([^"&]+)"')


async def _register(client: AsyncClient, posta: str = POSTA):
    return await client.post("/registracija", data={"posta": posta})


def _token(html: str) -> str:
    found = TOKEN.search(html)
    assert found, "страницата не го понуди линкот"
    return found.group(1)


async def _enter(client: AsyncClient, html: str):
    return await client.get(f"/vlez?t={_token(html)}", follow_redirects=False)


async def _sign_up(client: AsyncClient, posta: str = POSTA):
    """Цел пат: отворање сметка и влегување преку линкот."""
    return await _enter(client, (await _register(client, posta)).text)


# ==========================================================================
# Формуларите
# ==========================================================================
async def test_the_forms_open(db_client: AsyncClient) -> None:
    for path in ("/registracija", "/najava"):
        assert (await db_client.get(path)).status_code == 200, path


async def test_the_header_offers_entry_when_nobody_is_in(
    db_client: AsyncClient,
) -> None:
    assert 'href="/najava"' in (await db_client.get("/")).text


async def test_no_password_is_ever_asked_for(db_client: AsyncClient) -> None:
    for path in ("/registracija", "/najava"):
        assert 'type="password"' not in (await db_client.get(path)).text, path


async def test_only_the_address_is_asked_for(db_client: AsyncClient) -> None:
    """Едно поле, не две - корисничко име веќе нема."""
    for path in ("/registracija", "/najava"):
        html = (await db_client.get(path)).text
        assert 'name="posta"' in html, path
        assert 'name="ime"' not in html, path


async def test_accounts_are_declared_off_when_the_server_has_no_mail(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """На Render Free излезните SMTP порти се блокирани, па сметките не
    можат да работат. Страницата мора да го каже отворено - формулар што
    ветува писмо што не доаѓа е полош од никаков.
    """
    from app.api.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "_accounts_off", lambda: True)

    for path in ("/registracija", "/najava"):
        page = await client.get(path)
        assert page.status_code == 200, path
        assert "Сметките се исклучени" in page.text, path
        assert 'method="post"' not in page.text, path

    posted = await client.post("/registracija", data={"posta": "nov@primer.mk"})
    assert posted.status_code == 200
    assert "Сметките се исклучени" in posted.text


# ==========================================================================
# Отворање сметка
# ==========================================================================
async def test_registration_sends_a_link_instead_of_logging_in(
    db_client: AsyncClient,
) -> None:
    """Сметката не е активна додека адресата не е потврдена."""
    response = await _register(db_client)
    assert response.status_code == 200
    assert POSTA in response.text
    # Уште не е внатре.
    assert IME not in (await db_client.get("/")).text


async def test_a_letter_that_did_not_go_is_not_claimed_as_sent(
    db_client: AsyncClient,
) -> None:
    """Поштата е исклучена во тестовите, како и кога серверот нема да
    одговори. „Провери ја поштата" тогаш е лага - човекот чека нешто што
    нема да дојде.
    """
    response = await _register(db_client)
    assert "Писмото не тргна" in response.text
    assert "Провери ја поштата" not in response.text


async def test_the_link_from_the_letter_lets_the_person_in(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client)
    html = (await db_client.get("/")).text
    assert IME in html
    assert "одјави се" in html


async def test_a_confirmed_account_goes_to_the_picker(
    db_client: AsyncClient,
) -> None:
    """Нова сметка нема ништо во листата, па списокот со сите попусти не е
    следниот чекор - изборот е.
    """
    response = await _sign_up(db_client)
    assert response.status_code == 303
    assert response.headers["location"] == "/izbor"


async def test_a_bad_address_comes_back_with_the_reason(
    db_client: AsyncClient,
) -> None:
    response = await _register(db_client, posta="ne-e-adresa")
    assert "адреса" in response.text
    # Напишаното не исчезнува - инаку се пишува сè одново.
    assert "ne-e-adresa" in response.text


async def test_a_taken_address_points_at_entering_instead(
    db_client: AsyncClient,
) -> None:
    await _register(db_client)
    response = await _register(db_client)
    assert "веќе има сметка" in response.text


# ==========================================================================
# Влез
# ==========================================================================
async def test_entering_with_the_address(db_client: AsyncClient) -> None:
    """По првата потврда, најавата не бара пошта."""
    await _sign_up(db_client)
    await db_client.post("/odjava", follow_redirects=False)
    assert IME not in (await db_client.get("/")).text

    response = await db_client.post(
        "/najava", data={"posta": POSTA}, follow_redirects=False
    )
    assert response.status_code == 303
    assert IME in (await db_client.get("/")).text


async def test_an_unknown_address_says_so(db_client: AsyncClient) -> None:
    response = await db_client.post("/najava", data={"posta": "nikogas@primer.mk"})
    assert response.status_code == 200
    assert "Нема сметка" in response.text


async def test_an_unconfirmed_account_gets_the_link_again(
    db_client: AsyncClient,
) -> None:
    """Потврдата на адресата е единственото нешто што оди по пошта - и не
    смее да се прескокне со најава.
    """
    await _register(db_client)  # без отворање на линкот
    response = await db_client.post(
        "/najava", data={"posta": POSTA}, follow_redirects=False
    )
    assert response.status_code == 200
    assert "/vlez?t=" in response.text
    assert IME not in (await db_client.get("/")).text


async def test_a_used_link_does_not_work_twice(db_client: AsyncClient) -> None:
    registered = await _register(db_client)
    await _enter(db_client, registered.text)
    await db_client.post("/odjava", follow_redirects=False)

    again = await _enter(db_client, registered.text)
    assert again.status_code == 200
    assert "Линкот не важи" in again.text


@pytest.mark.parametrize("rubbish", ["", "ne-e-token", "a.b.c"])
async def test_a_broken_link_says_so_instead_of_failing(
    db_client: AsyncClient, rubbish: str
) -> None:
    response = await db_client.get(f"/vlez?t={rubbish}")
    assert response.status_code == 200
    assert "Линкот не важи" in response.text


async def test_the_entry_forms_redirect_when_already_in(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client)
    for path in ("/najava", "/registracija"):
        response = await db_client.get(path, follow_redirects=False)
        assert response.status_code == 303, path


async def test_logout_needs_a_post(db_client: AsyncClient) -> None:
    """Врска што одјавува може да ја активира туѓа страница, или самиот
    прелистувач при предвчитување.
    """
    assert (await db_client.get("/odjava")).status_code == 405


# ==========================================================================
# Листата оди на човекот
# ==========================================================================
async def test_choosing_needs_an_account(db_client: AsyncClient) -> None:
    """Листата живее на сметката: без неа нема каде да се зачува."""
    for path in ("/izbor", "/najdi?q=кафе"):
        response = await db_client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"] == "/registracija", path


async def test_a_visitor_cannot_follow_anything_through_the_url(
    db_client: AsyncClient,
) -> None:
    """Ни со рачно напишан линк - нема каде да се зачува."""
    html = (await db_client.get("/?izbor=kafe")).text
    assert "Следиш:" not in html


async def test_the_list_comes_back_after_signing_in_again(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client)
    await db_client.get("/?izbor=masla")
    await db_client.post("/odjava", follow_redirects=False)
    assert "Следиш:" not in (await db_client.get("/")).text

    await db_client.post(
        "/najava", data={"posta": POSTA}, follow_redirects=False
    )
    assert "Масла и масти" in (await db_client.get("/")).text


async def test_the_list_follows_the_person_not_the_device(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client)
    await db_client.get("/?izbor=kafe")
    await db_client.post("/odjava", follow_redirects=False)

    # По одјава изборот не смее да остане на уредот - следниот човек на
    # истиот компјутер не смее да ја наследи туѓата листа.
    assert "Следиш:" not in (await db_client.get("/")).text


async def test_two_people_on_one_browser_do_not_mix(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client, "prviot@primer.mk")
    await db_client.get("/?izbor=kafe")
    await db_client.post("/odjava", follow_redirects=False)

    await _sign_up(db_client, "vteriot@primer.mk")
    await db_client.get("/?izbor=pelenki")
    html = (await db_client.get("/")).text
    assert "Пелени и марамици" in html
    assert "Кафе" not in html


async def test_an_empty_list_is_invited_to_be_filled(
    db_client: AsyncClient,
) -> None:
    """Ситна врска не беше доволна - првиот корисник не ја забележа."""
    await _sign_up(db_client)
    html = (await db_client.get("/")).text
    assert "Направи си листа" in html
    assert IME in html


async def test_the_invitation_goes_away_once_there_is_a_list(
    db_client: AsyncClient,
) -> None:
    await _sign_up(db_client)
    assert "Направи си листа" not in (await db_client.get("/?izbor=kafe")).text


async def test_a_visitor_without_an_account_is_not_invited(
    db_client: AsyncClient,
) -> None:
    """Понудата има смисла само кога има каде да се зачува."""
    assert "Направи си листа" not in (await db_client.get("/")).text
