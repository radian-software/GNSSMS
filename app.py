#!/usr/bin/env python3

import flask
import twilio

app = flask.Flask(__name__)


@app.route("/api/v0/twilio/inbound", methods=["POST"])
def route_inbound():
    print("got request from twilio:", dict(flask.request.form))
    return "", 204
