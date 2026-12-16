import os
from datetime import datetime, timezone
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, abort, jsonify, render_template, request


app = Flask(__name__)
app.config["DYNAMODB_TABLE"] = os.environ.get(
    "DYNAMODB_TABLE", "travelgo-contact-messages"
)
app.config["SNS_TOPIC_ARN"] = os.environ.get("SNS_TOPIC_ARN")

# Main website pages remain in the templates folder.
MAIN_PAGES = {
    "home.html",
    "about.html",
    "booking.html",
    "contact.html",
    "destinations.html",
    "planner.html",
}


class ContactSubmissionError(Exception):
    pass


def submit_contact_message(name, email, message):
    topic_arn = app.config["SNS_TOPIC_ARN"]
    if not topic_arn:
        app.logger.error("SNS_TOPIC_ARN is not configured")
        raise ContactSubmissionError("SNS_TOPIC_ARN is not configured")

    item = {
        "message_id": str(uuid4()),
        "name": name,
        "email": email,
        "message": message,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        dynamodb = boto3.resource("dynamodb")
        sns = boto3.client("sns")
        dynamodb.Table(app.config["DYNAMODB_TABLE"]).put_item(Item=item)
        sns.publish(
            TopicArn=topic_arn,
            Subject="New TravelGo contact message",
            Message=(
                f"Name: {name}\n"
                f"Email: {email}\n"
                f"Message: {message}\n"
                f"Message ID: {item['message_id']}"
            ),
        )
    except (BotoCoreError, ClientError) as error:
        app.logger.exception("Failed to submit contact message to AWS services")
        raise ContactSubmissionError(
            "AWS contact services are unavailable"
        ) from error


def non_negative_number(value, field_name):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be a number")
    if number < 0:
        raise ValueError(f"{field_name} cannot be negative")
    return number


def calculate_budget(data):
    destination = str(data.get("destination", "")).strip()
    try:
        days = int(data.get("days"))
        travellers = int(data.get("travellers"))
    except (TypeError, ValueError):
        raise ValueError(
            "Number of days and number of travellers must be whole numbers"
        )

    if not destination:
        raise ValueError("Destination is required")
    if days < 1:
        raise ValueError("Number of days must be at least 1")
    if travellers < 1:
        raise ValueError("Number of travellers must be at least 1")

    costs = {
        "stay": non_negative_number(data.get("stay", 0), "Stay cost"),
        "food": non_negative_number(data.get("food", 0), "Food cost"),
        "transport": non_negative_number(
            data.get("transport", 0), "Transport cost"
        ),
        "other": non_negative_number(
            data.get("other", 0), "Other expenses"
        ),
    }
    total = sum(costs.values())

    return {
        "destination": destination,
        "days": int(days),
        "travellers": int(travellers),
        "costs": costs,
        "total": round(total, 2),
        "per_traveller": round(total / travellers, 2),
        "per_day": round(total / days, 2),
    }


@app.route("/")
def index():
    return render_template("home.html")


@app.route("/<page>", methods=["GET", "POST"])
def main_page(page):
    if page in MAIN_PAGES:
        if page == "contact.html" and request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            message = request.form.get("message", "").strip()

            if not name or not email or not message:
                return render_template(
                    "contact.html",
                    contact_error="Please complete all fields.",
                    contact_success=False,
                ), 400

            try:
                submit_contact_message(name, email, message)
            except ContactSubmissionError:
                return render_template(
                    "contact.html",
                    contact_error=(
                        "We could not submit your message right now. "
                        "Please try again later."
                    ),
                    contact_success=False,
                ), 503

            return render_template(
                "contact.html",
                contact_error=None,
                contact_success=True,
            )

        if page == "planner.html" and request.method == "POST":
            try:
                budget = calculate_budget(request.form)
            except ValueError as error:
                return render_template(
                    "planner.html",
                    budget=None,
                    budget_error=str(error),
                ), 400
            return render_template(
                "planner.html",
                budget=budget,
                budget_error=None,
            )

        return render_template(page)

    abort(404)


@app.post("/contact")
def contact_alias():
    return main_page("contact.html")


@app.post("/api/contact")
def api_contact():
    data = request.get_json(silent=True) or request.form
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip()
    message = str(data.get("message", "")).strip()

    if not name or not email or not message:
        return jsonify(error="name, email and message are required"), 400

    try:
        submit_contact_message(name, email, message)
    except ContactSubmissionError:
        return jsonify(
            error="Contact services are unavailable; please try again later"
        ), 503

    return jsonify(success=True), 201


@app.post("/api/budget")
@app.post("/budget")
def api_budget():
    data = request.get_json(silent=True) or request.form
    try:
        budget = calculate_budget(data)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(budget)


@app.get("/api/destinations")
def destinations():
    return jsonify(
        [
            {
                "name": "Kerala",
                "slug": "kerala",
                "description": (
                    "Backwaters, tea gardens, beaches and waterfalls."
                ),
            },
            {
                "name": "Goa",
                "slug": "goa",
                "description": "Beaches, cafes, heritage streets and markets.",
            },
            {
                "name": "Kashmir",
                "slug": "kashmir",
                "description": (
                    "Lakes, mountains, gardens and scenic valleys."
                ),
            },
            {
                "name": "Ooty",
                "slug": "ooty",
                "description": "Tea gardens, lakes and beautiful viewpoints.",
            },
        ]
    )


@app.get("/health")
@app.get("/api/health")
def health():
    return jsonify(status="ok", service="TravelGo")


@app.route("/users/<page>")
def user_page(page):
    if page in {"profile.html", "user_dashboard.html"}:
        return render_template(f"users/{page}")
    abort(404)


@app.route("/admin/<page>")
def admin_page(page):
    if page in {"admin_dashboard.html", "manage_bookings.html"}:
        return render_template(f"admin/{page}")
    abort(404)


@app.route("/cloud/<page>")
def cloud_page(page):
    if page == "cloud_services.html":
        return render_template(f"cloud/{page}")
    abort(404)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
