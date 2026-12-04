"""Optional SMTP password recovery; credentials remain environment-only."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit
from app.store import APIError

def reset_mail_config():
    host=os.environ.get("STEELMATE_SMTP_HOST")
    sender=os.environ.get("STEELMATE_SMTP_FROM")
    origin=os.environ.get("STEELMATE_PUBLIC_ORIGIN","").rstrip("/")
    parts=urlsplit(origin)
    if not host or not sender or parts.scheme!="https" or not parts.netloc or parts.path or parts.query or parts.fragment:
        raise APIError(503,"Password recovery mail service is not configured")
    return {"host":host,"sender":sender,"origin":origin,
            "port":int(os.environ.get("STEELMATE_SMTP_PORT","587")),
            "user":os.environ.get("STEELMATE_SMTP_USER"),
            "password":os.environ.get("STEELMATE_SMTP_PASSWORD")}

def send_reset(config,result):
    msg=EmailMessage()
    msg["Subject"]="Steelmate password reset"
    msg["From"]=config["sender"]
    msg["To"]=result["email"]
    link=config["origin"]+"/#reset?token="+result["token"]
    msg.set_content("Use this link to reset your password within 30 minutes:\n"+link+
                    "\n\nIf you did not request this reset, ignore this message.")
    context=ssl.create_default_context()
    cls=smtplib.SMTP_SSL if config["port"]==465 else smtplib.SMTP
    args={"context":context} if config["port"]==465 else {}
    with cls(config["host"],config["port"],timeout=15,**args) as client:
        if config["port"]!=465:
            client.starttls(context=context)
        if config["user"]:
            client.login(config["user"],config["password"] or "")
        client.send_message(msg)
