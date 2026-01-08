from fastapi import FastAPI, Request, Response
from twilio.twiml.messaging_response import MessagingResponse
from dotenv import load_dotenv
from openai import OpenAI
from collections import deque
import requests
from bs4 import BeautifulSoup
import os
import re

# ---------------- CONFIG ----------------
WEBSITE_URL = "https://www.capsme.fr/en"
OFFICIAL_WEBSITE = "https://www.capsme.fr/en"
MAX_SITE_CHARS = 12000
MAX_HISTORY = 6
# ----------------------------------------

load_dotenv()
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

app = FastAPI()

# Load system prompt
with open("prompt.txt", "r") as f:
    SYSTEM_PROMPT = f.read()

# Memory per user
USER_HISTORY = {}

# -------- SCRAPE WEBSITE ON STARTUP --------
def scrape_website(url: str) -> str:
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(url, headers=headers, timeout=15)
    soup = BeautifulSoup(r.text, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    text = soup.get_text(separator=" ")
    text = re.sub(r"\s+", " ", text)
    return text[:MAX_SITE_CHARS]

print("🔍 Loading CAPS ME website content...")
WEBSITE_CONTEXT = scrape_website(WEBSITE_URL)
print("✅ Website content loaded")

# -------- FORCE CORRECT WEBSITE (SAFETY) --------
def enforce_correct_website(text: str) -> str:
    wrong_domains = [
        "capsme.com",
        "www.capsme.com",
        "http://capsme.com",
        "https://capsme.com"
    ]
    for d in wrong_domains:
        text = text.replace(d, OFFICIAL_WEBSITE)
    return text

# -------- REMOVE WEBSITE UNLESS USER ASKS --------
def remove_unsolicited_website_mentions(text: str, user_message: str) -> str:
    ask_words = ["website", "site", "link", "official", "url"]
    user_asked = any(w in user_message.lower() for w in ask_words)

    if not user_asked:
        text = text.replace(OFFICIAL_WEBSITE, "")
        text = text.replace("our website", "")
        text = text.replace("the website", "")
        text = text.replace("visit our website", "")
        text = text.replace("refer our website", "")

    return text.strip()

# -------- IMAGE REQUEST DETECTION --------
def is_image_request(text: str) -> bool:
    return any(
        word in text.lower()
        for word in ["image", "images", "photo", "photos", "picture", "show"]
    )

# -------- CHATGPT WITH MEMORY --------
def ask_chatgpt(user_number: str, user_message: str) -> str:
    if user_number not in USER_HISTORY:
        USER_HISTORY[user_number] = deque(maxlen=MAX_HISTORY)

    USER_HISTORY[user_number].append(
        {"role": "user", "content": user_message}
    )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "system",
            "content": f"WEBSITE INFORMATION:\n{WEBSITE_CONTEXT}"
        }
    ]

    messages.extend(USER_HISTORY[user_number])

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        temperature=0.2
    )

    reply = response.choices[0].message.content.strip()
    reply = enforce_correct_website(reply)
    reply = remove_unsolicited_website_mentions(reply, user_message)

    USER_HISTORY[user_number].append(
        {"role": "assistant", "content": reply}
    )

    return reply

# -------- WHATSAPP WEBHOOK --------
@app.post("/whatsapp")
async def whatsapp_webhook(request: Request):
    form = await request.form()
    user_message = form.get("Body", "").strip()
    user_number = form.get("From", "")

    print(f"[INCOMING] {user_number}: {user_message}")

    resp = MessagingResponse()

    try:
        if is_image_request(user_message):
            reply = (
                "Sorry 😊\n"
                "I’m not able to share images at the moment.\n\n"
                "I can still help you with:\n"
                "• Product details\n"
                "• Pricing information\n"
                "• Compatibility and usage\n\n"
                "Just let me know 👍"
            )
        else:
            reply = ask_chatgpt(user_number, user_message)

        resp.message(reply)

    except Exception as e:
        print("ERROR:", e)
        resp.message(
            "Sorry, I’m having trouble right now. Please try again."
        )

    # ⚠️ MUST be text/xml for Twilio WhatsApp
    return Response(
        content=str(resp),
        media_type="text/xml"
    )
