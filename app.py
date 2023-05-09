#!/usr/bin/env python3

import os
import re
import threading
import time
import typing

import bs4
import dateparser
import datetime
import dotenv
import flask
import requests
import twilio.rest
import twilio.request_validator

dotenv.load_dotenv()

app = flask.Flask(__name__)

twilio_client = twilio.rest.Client(
    username=os.environ["TWILIO_KEY"],
    password=os.environ["TWILIO_SECRET"],
    account_sid=os.environ["TWILIO_SID"],
)


twilio_validator = twilio.request_validator.RequestValidator(
    os.environ["TWILIO_AUTH_TOKEN"]
)


USAGE_INFO = "This is the GNSS Reflections SMS API. Send a message with your favorite date in any format and get back p038 data from unavco. Results may take 1-2 minutes to be delivered"


def log(msg):
    print(msg)


def submit_gnss_query(date):
    year = str(date.year)
    doy = str(date.timetuple().tm_yday)
    log(f"Submitting query for year={year} doy={doy}")
    resp = requests.post(
        "https://gnss-reflections.org/api",
        params={
            "archive": "unavco",
            "station": "p038",
            "year": year,
            "doy": doy,
        },
    )
    resp.raise_for_status()
    m = re.search(r'K4jobstatus\("([^"]+)"\)', resp.text)
    if not m:
        errmsg = "Failed to parse K4jobstatus out of HTML response"
        m = re.search(r'(?s)"alert">[^<]+<span>([^<]+)', resp.text)
        if m:
            errmsg = m.group(1)
        raise Exception(errmsg)
    return m.group(1)  # uuid


def wait_for_gnss_query(uuid):
    start_time = datetime.datetime.now()
    while True:
        resp = requests.get(f"https://gnss-reflections.org/status_test2/{uuid}")
        resp.raise_for_status()
        j = resp.json()
        status = j["status"]
        log(f"Checked query status for uuid={uuid}, got status={status}")
        if status == "failed":
            return Exception("Queue processing returned failed result")
        result = j["result"]
        if result == "None":
            raise Exception(
                bs4.BeautifulSoup(
                    j.get(
                        "result3",
                        "An unknown error occurred while waiting for the results to become ready",
                    )
                )
                .get_text()
                .removeprefix("Result: ")
            )
        if result:
            return result
        time.sleep(5)
        if datetime.datetime.now() - start_time > datetime.timedelta(minutes=2):
            raise Exception("Timeout waiting for queue to process query")


def get_response_or_error(requestor_message):
    probable_date = dateparser.parse(requestor_message, settings={"TIMEZONE": "UTC"})
    if not probable_date:
        return {"type": "text", "content": USAGE_INFO}
    uuid = submit_gnss_query(probable_date)
    image_url = wait_for_gnss_query(uuid)
    return {"type": "image", "url": image_url}


def send_message(to_number, our_number, msg):
    if msg["type"] == "text":
        twilio_client.messages.create(
            to=to_number, from_=our_number, body=msg["content"]
        )
    elif msg["type"] == "image":
        twilio_client.messages.create(
            to=to_number, from_=our_number, body=msg["url"]
        )  # fallback for if mms is broken
        twilio_client.messages.create(
            to=to_number, from_=our_number, media_url=[msg["url"]]
        )
    else:
        raise Exception("Unexpected message type")


def respond_to_request(requestor_number, our_number, requestor_message):
    try:
        resp = get_response_or_error(requestor_message)
    except Exception as e:
        resp = {"type": "text", "content": f"Got an unexpected error: {str(e)}"}
    log(
        f"Sending response to {requestor_number} from {our_number}, message: {repr(resp)}"
    )
    send_message(requestor_number, our_number, resp)


@app.route("/api/v0/invite", methods=["POST"])
def route_invite():
    j: typing.Any = flask.request.json
    if j.get("secret", "") != os.environ["ADMIN_SECRET"]:
        return "Unauthorized", 401
    to_number = j["to_number"]
    from_number = j["from_number"]
    send_message(to_number, from_number, {"type": "text", "content": j["message"]})
    send_message(to_number, from_number, {"type": "text", "content": USAGE_INFO})
    return "", 204


@app.route("/api/v0/twilio/inbound", methods=["POST"])
def route_inbound():
    sig = flask.request.headers.get("X-Twilio-Signature", "")
    if (
        not twilio_validator.validate(
            flask.request.url.replace("http://", "https://"), flask.request.form, sig
        )
        and flask.request.form.get("AdminSecret", "") != os.environ["ADMIN_SECRET"]
    ):
        return "Unauthorized", 401
    from_number = flask.request.form["From"]
    to_number = flask.request.form["To"]
    message_body = flask.request.form["Body"]
    log(
        f"Got inbound message from {from_number} to {to_number}, body: {repr(message_body)}"
    )
    threading.Thread(
        target=lambda: respond_to_request(from_number, to_number, message_body),
        daemon=True,
    ).start()
    return "", 204
