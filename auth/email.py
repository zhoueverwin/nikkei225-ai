"""Transactional email via Resend.

In dev (RESEND_API_KEY unset), links are printed to stdout instead of sent.
All copy is in Japanese — this is a JP-only product.
"""

from __future__ import annotations

import resend

from config import FRONTEND_URL, RESEND_API_KEY, RESEND_FROM_EMAIL

_DEV = not RESEND_API_KEY

if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY


def _send(to: str, subject: str, html: str, text: str) -> None:
    if _DEV:
        print(f"\n[DEV EMAIL → {to}]\nSubject: {subject}\n{text}\n")
        return
    resend.Emails.send({
        "from": RESEND_FROM_EMAIL,
        "to": [to],
        "subject": subject,
        "html": html,
        "text": text,
    })


def send_verification_email(to: str, token: str) -> None:
    link = f"{FRONTEND_URL}/auth/verify?token={token}"
    subject = "【Nikkei225 AI】メールアドレスの確認"
    text = (
        "Nikkei225 AI をご利用いただきありがとうございます。\n\n"
        "以下のリンクをクリックして、メールアドレスを確認してください（24時間有効）:\n"
        f"{link}\n\n"
        "このメールに心当たりがない場合は、破棄してください。"
    )
    html = f"""
    <p>Nikkei225 AI をご利用いただきありがとうございます。</p>
    <p>以下のボタンをクリックして、メールアドレスを確認してください（24時間有効）:</p>
    <p><a href="{link}" style="display:inline-block;padding:12px 24px;background:#0066AA;color:#fff;text-decoration:none;border-radius:4px;">メールアドレスを確認する</a></p>
    <p style="font-size:12px;color:#666;">ボタンが機能しない場合: <a href="{link}">{link}</a></p>
    <p style="font-size:12px;color:#999;">このメールに心当たりがない場合は、破棄してください。</p>
    """
    _send(to, subject, html, text)


def send_password_reset_email(to: str, token: str) -> None:
    link = f"{FRONTEND_URL}/auth/reset?token={token}"
    subject = "【Nikkei225 AI】パスワード再設定"
    text = (
        "パスワード再設定のリクエストを受け付けました。\n\n"
        "以下のリンクから新しいパスワードを設定してください（1時間有効）:\n"
        f"{link}\n\n"
        "このリクエストに心当たりがない場合は、破棄してください。"
    )
    html = f"""
    <p>パスワード再設定のリクエストを受け付けました。</p>
    <p>以下のボタンから新しいパスワードを設定してください（1時間有効）:</p>
    <p><a href="{link}" style="display:inline-block;padding:12px 24px;background:#0066AA;color:#fff;text-decoration:none;border-radius:4px;">パスワードを再設定する</a></p>
    <p style="font-size:12px;color:#666;">ボタンが機能しない場合: <a href="{link}">{link}</a></p>
    <p style="font-size:12px;color:#999;">このリクエストに心当たりがない場合は、破棄してください。</p>
    """
    _send(to, subject, html, text)
