from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import os
import time
import resend
import random
from datetime import date, datetime, timedelta, timezone
from dotenv import load_dotenv
from email.message import EmailMessage
from flask import flash
from supabase import AuthApiError
import uuid
from urllib.parse import quote
import boto3
import sqlite3
import secrets
import re
from flask import abort

import json
import traceback

from supabase import create_client

import bcrypt
import requests

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

import xml.etree.ElementTree as ET
from flask import Response

# ================= INIT =================
app = Flask(__name__)
app.secret_key = 'motteck_super_secret_key'

load_dotenv()




# ================= CLOUDFLARE R2 =================
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID")
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY")
R2_BUCKET_NAME = os.environ.get("R2_BUCKET_NAME", "motteck-images")
R2_ENDPOINT = os.environ.get("R2_ENDPOINT")

r2_client = boto3.client(
    "s3",
    endpoint_url=R2_ENDPOINT,
    aws_access_key_id=R2_ACCESS_KEY_ID,
    aws_secret_access_key=R2_SECRET_ACCESS_KEY,
    region_name="auto"
)

# ================= SUPABASE =================
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


# ================= EMAIL =================
GMAIL_USER = os.environ.get("GMAIL_USER")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD")

RESEND_API_KEY = os.getenv("RESEND_API_KEY")
resend.api_key = RESEND_API_KEY

# ================= LOGIN SECURITY =================
limiter = Limiter(get_remote_address, app=app)

ADMIN_USER = os.getenv("ADMIN_USER")
ADMIN_PASS_HASH = os.getenv("ADMIN_PASS_HASH").encode()

FAILED_ATTEMPTS = {}
LOCK_TIME = 600

RECAPTCHA_SECRET = os.getenv("RECAPTCHA_SECRET")
RECAPTCHA_SITE_KEY = os.getenv("RECAPTCHA_SITE_KEY")

# ================= RECAPTCHA =================

def verify_recaptcha(token):

    if not token or not RECAPTCHA_SECRET:
        return False

    try:

        response = requests.post(
            "https://www.google.com/recaptcha/api/siteverify",
            data={
                "secret": RECAPTCHA_SECRET,
                "response": token
            },
            timeout=10
        )

        response.raise_for_status()

        result = response.json()

        return result.get("success") is True

    except Exception as e:

        print("RECAPTCHA VERIFICATION ERROR:", str(e))

        return False

# ================= SITEMAP =================        
@app.route("/sitemap.xml", methods=["GET"])
def sitemap():

    try:
        base_url = "https://mottecknetwork.com"

        # Create sitemap XML
        urlset = ET.Element(
            "urlset",
            xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        )

        # Homepage
        home = ET.SubElement(urlset, "url")
        ET.SubElement(home, "loc").text = base_url + "/"

        # Fetch published posts
        response = (
            supabase
            .table("posts")
            .select("id, created_at")
            .execute()
        )

        posts = response.data or []

        # Add individual post pages
        for post in posts:

            post_url = ET.SubElement(urlset, "url")

            ET.SubElement(
                post_url,
                "loc"
            ).text = f"{base_url}/post/{post['id']}"

            if post.get("created_at"):
                ET.SubElement(
                    post_url,
                    "lastmod"
                ).text = post["created_at"][:10]

        # Generate XML
        xml_content = ET.tostring(
            urlset,
            encoding="utf-8",
            xml_declaration=True
        )

        return Response(
            xml_content,
            mimetype="application/xml"
        )

    except Exception as e:

        print("SITEMAP ERROR:", repr(e))

        return "Could not generate sitemap", 500

# ================= TIME AGO =================
def time_ago(dt_str):
    try:
        dt = datetime.fromisoformat(dt_str.replace("Z", ""))
        now = datetime.utcnow()
        diff = now - dt

        seconds = diff.total_seconds()

        if seconds < 60:
            return "Just now"
        elif seconds < 3600:
            return f"{int(seconds // 60)} min ago"
        elif seconds < 86400:
            return f"{int(seconds // 3600)} hrs ago"
        else:
            return f"{int(seconds // 86400)} days ago"

    except:
        return ""



# ================= USER REGISTRATION =================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        # ================= BASIC ACCOUNT INFORMATION =================

        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        account_type = request.form.get("account_type", "").strip().lower()

        # ================= INDIVIDUAL INFORMATION =================

        individual_phone = request.form.get(
            "individual_phone", ""
        ).strip()

        individual_location = request.form.get(
            "individual_location", ""
        ).strip()

        # ================= BUSINESS INFORMATION =================

        business_name = request.form.get("business_name", "").strip()
        business_category = request.form.get("business_category", "").strip()

        business_representative = request.form.get(
            "business_representative", ""
        ).strip()

        business_phone = request.form.get("business_phone", "").strip()
        business_location = request.form.get("business_location", "").strip()
        business_town = request.form.get("business_town", "").strip()

        business_description = request.form.get(
            "business_description", ""
        ).strip()

        business_years = request.form.get("business_years", "").strip()

        business_website = request.form.get(
            "business_website", ""
        ).strip()

        business_social_media = request.form.get(
            "business_social_media", ""
        ).strip()

        # ================= ALLOWED POSTING CATEGORIES =================

        selected_categories = request.form.getlist("allowed_categories")

        category_permissions = {
            "car_dealer": [
                "car",
                "truck"
            ],
            "truck_dealer": [
                "truck"
            ],
            "motorcycle_dealer": [
                "motobike"
            ],
            "spare_parts": [
                "spare_part",
                "accessorie"
            ]
        }

        allowed_categories = []

        # ================= BASIC VALIDATION =================

        if not full_name or not email or not password or not confirm_password:
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("register"))

        if len(password) < 6:
            flash(
                "Your password must be at least 6 characters long.",
                "error"
            )
            return redirect(url_for("register"))

        if account_type not in ["individual", "business"]:
            flash("Please choose an account type.", "error")
            return redirect(url_for("register"))

        # ================= INDIVIDUAL VALIDATION =================

        if account_type == "individual":

            if not individual_phone:
                flash("Please enter your phone number.", "error")
                return redirect(url_for("register"))

            if not individual_location:
                flash("Please enter your location.", "error")
                return redirect(url_for("register"))

        # ================= BUSINESS VALIDATION =================

        if account_type == "business":

            if not business_name:
                flash("Please enter your business name.", "error")
                return redirect(url_for("register"))

            if business_category not in category_permissions:
                flash("Please choose a valid business category.", "error")
                return redirect(url_for("register"))

            if not business_representative:
                flash(
                    "Please enter the business owner or representative.",
                    "error"
                )
                return redirect(url_for("register"))

            if not business_phone:
                flash("Please enter your business phone number.", "error")
                return redirect(url_for("register"))

            if not business_location:
                flash("Please enter your physical business location.", "error")
                return redirect(url_for("register"))

            if not business_town:
                flash("Please enter your town or city.", "error")
                return redirect(url_for("register"))

            if not business_description:
                flash("Please describe your business.", "error")
                return redirect(url_for("register"))

            if not business_years:
                flash(
                    "Please tell us how long the business has operated.",
                    "error"
                )
                return redirect(url_for("register"))

            # Validate categories selected for supported business types.

            permitted_categories = category_permissions.get(
                business_category,
                []
            )

            if permitted_categories:

                # Remove duplicates while preserving order.
                selected_categories = list(
                    dict.fromkeys(selected_categories)
                )

                # Reject categories not permitted for this business type.
                if any(
                    category not in permitted_categories
                    for category in selected_categories
                ):
                    flash(
                        "One or more selected posting categories are not allowed.",
                        "error"
                    )
                    return redirect(url_for("register"))

                if not selected_categories:
                    flash(
                        "Please select at least one category your business deals in.",
                        "error"
                    )
                    return redirect(url_for("register"))

                allowed_categories = selected_categories

        # ================= CREATE ACCOUNT AND PROFILE =================

        try:

            # ================= CREATE AUTH USER =================

            auth_response = supabase.auth.sign_up({
                "email": email,
                "password": password,
                "options": {
                    "email_redirect_to": url_for(
                        "email_confirmed",
                        _external=True
                    )
                }
            })

            user = auth_response.user

            print("========== REGISTRATION DEBUG ==========")
            print("AUTH RESPONSE USER:", user)
            print("AUTH RESPONSE SESSION:", bool(auth_response.session))

            if user:
                print("AUTH USER ID:", user.id)
                print("AUTH USER EMAIL:", user.email)

            print("========================================")

            if not user:
                flash(
                    "We couldn't create your account. Please try again.",
                    "error"
                )
                return redirect(url_for("register"))

            # ================= CREATE PROFILE =================

            profile_data = {
                "id": user.id,
                "full_name": full_name,
                "account_type": account_type,
                "allowed_categories": allowed_categories,
                "is_verified": False
            }

            # ================= ADD INDIVIDUAL DATA =================

            if account_type == "individual":

                profile_data.update({
                    "phone": individual_phone,
                    "business_location": individual_location
                })

            # ================= ADD BUSINESS DATA =================

            if account_type == "business":

                profile_data.update({
                    "business_name": business_name,
                    "business_category": business_category,
                    "business_representative": business_representative,
                    "business_phone": business_phone,
                    "business_location": business_location,
                    "business_town": business_town,
                    "business_description": business_description,
                    "business_years": business_years,
                    "business_website": business_website or None,
                    "business_social_media": business_social_media or None
                })

            # ================= SAVE PROFILE =================

            profile_response = supabase.table(
                "profiles"
            ).insert(profile_data).execute()

            if not profile_response.data:
                flash(
                    "Your account could not be completed. Please try again.",
                    "error"
                )
                return redirect(url_for("register"))

            # ================= REGISTRATION SUCCESS =================

            return redirect(
                url_for(
                    "email_confirmation_sent",
                    email=email
                )
            )

        # ================= ERROR HANDLING =================

        except Exception as e:

            print("REGISTRATION ERROR:", str(e))

            error_message = str(e).lower()

            # ================= DUPLICATE EMAIL =================

            if (
                "already registered" in error_message
                or "already exists" in error_message
                or "user_already_exists" in error_message
            ):
                flash(
                    "An account with this email already exists. "
                    "Please log in instead.",
                    "error"
                )

            else:
                flash(
                    "We couldn't create your account right now. "
                    "Please try again.",
                    "error"
                )

            return redirect(url_for("register"))

    return render_template("register.html")


# =========================================================
# EMAIL CONFIRMATION - CHECK YOUR EMAIL
# =========================================================

@app.route("/email-confirmation")
def email_confirmation_sent():

    email = request.args.get("email", "")

    return render_template(
        "email_confirmation.html",
        email=email
    )


# =========================================================
# EMAIL CONFIRMATION - SUCCESS
# =========================================================

@app.route("/email-confirmed")
def email_confirmed():

    return render_template(
        "email_confirmed.html"
    )


# ================= USER LOGIN =================
@app.route("/login", methods=["GET", "POST"])
def login_user():

    if request.method == "POST":

        login = request.form.get("login", "").strip().lower()
        password = request.form.get("password", "")

        if not login or not password:
            flash("Please enter your email and password.", "error")
            return render_template("login.html")

        # ================= AUTHENTICATION =================

        try:

            response = supabase.auth.sign_in_with_password({
                "email": login,
                "password": password
            })

        except Exception as e:

            print("LOGIN AUTH ERROR:", repr(e))

            error_message = str(e).lower()

            if (
                "email_not_confirmed" in error_message
                or "email not confirmed" in error_message
            ):

                flash(
                    "Please confirm your email address before logging in. "
                    "Check your inbox for the MOTTECK confirmation link.",
                    "error"
                )

            else:

                flash(
                    "Invalid email or password.",
                    "error"
                )

            return render_template("login.html")


        user = response.user

        if not user:

            flash(
                "Unable to sign you in. Please try again.",
                "error"
            )

            return render_template("login.html")


        # ================= GET PROFILE =================

        try:

            profile_response = supabase.table("profiles") \
                .select("*") \
                .eq("id", user.id) \
                .execute()

            profile_data = profile_response.data

            if not profile_data:

                print(
                    "LOGIN PROFILE ERROR: "
                    f"No profile found for user {user.id}"
                )

                # The authentication succeeded, but the MOTTECK
                # profile does not exist.

                flash(
                    "Your account was authenticated, but your MOTTECK "
                    "profile could not be found. Please contact support.",
                    "error"
                )

                return render_template("login.html")


            profile = profile_data[0]


        except Exception as e:

            print("LOGIN PROFILE ERROR:", repr(e))

            flash(
                "We couldn't load your MOTTECK profile. "
                "Please try again.",
                "error"
            )

            return render_template("login.html")


        # ================= CREATE LOGIN SESSION =================

        session["user_logged_in"] = True
        session["user_id"] = user.id
        session["email"] = user.email
        session["full_name"] = profile.get("full_name")
        session["account_type"] = profile.get("account_type")

        flash("Welcome back!", "success")

        return redirect(url_for("home"))


    return render_template("login.html")

# =========================================================
# MOTTECK GOOGLE AUTHENTICATION
# =========================================================

MOTTECK_GOOGLE_CALLBACK = "https://mottecknetwork.com/auth/callback"


# =========================================================
# START GOOGLE LOGIN
# =========================================================

@app.route("/auth/google")
def google_login():

    try:
        response = supabase.auth.sign_in_with_oauth({
            "provider": "google",
            "options": {
                "redirect_to": MOTTECK_GOOGLE_CALLBACK
            }
        })

        if not response or not response.url:
            flash("Unable to start Google sign-in. Please try again.", "error")
            return redirect(url_for("register"))

        return redirect(response.url)

    except Exception as e:
        print("GOOGLE LOGIN START ERROR:", repr(e))
        flash("Google sign-in could not be started. Please try again.", "error")
        return redirect(url_for("register"))


# ================= SPONSORED SCORE =================
def sponsored_score(post):
    views = post.get("views", 0)
    likes = post.get("likes", 0)

    score = (views * 0.7) + (likes * 2)

    # rotation boost
    score += random.uniform(1, 5)

    return score

# ========= adimn dashboard ===============
@app.route("/admin-dashboard")
def admin_dashboard():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    return render_template(
        "admin_dashboard.html",
        logged_in=True
    )

# =========================================================
# ADMIN - LOAD PENDING SUBMISSIONS
# =========================================================

@app.route("/admin/submissions")
def admin_submissions():

    if not session.get("logged_in"):
        return jsonify({
            "error": "Unauthorized"
        }), 403

    try:

        response = (
            supabase
            .table("post_submissions")
            .select("*")
            .eq("status", "pending")
            .order("created_at", desc=True)
            .execute()
        )

        submissions = response.data or []

        # =========================================
        # GET SELLER INFORMATION
        # =========================================

        for submission in submissions:

            user_id = submission.get("user_id")

            # Default values
            submission["submitter_name"] = (
                submission.get("submitter_name")
                or "Unknown user"
            )

            submission["submitter_email"] = (
                submission.get("submitter_email")
                or "Not available"
            )

            submission["submitter_phone"] = (
                submission.get("submitter_phone")
                or "Not available"
            )

            submission["submitter_account_type"] = (
                submission.get("submitter_account_type")
                or submission.get("account_type")
                or "Not available"
            )

            submission["business_name"] = (
                submission.get("business_name") or ""
            )

            submission["submitter_location"] = (
                submission.get("submitter_location") or ""
            )

            if not user_id:
                continue

            # =========================================
            # GET PROFILE INFORMATION
            # =========================================

            try:

                profile_response = (
                    supabase
                    .table("profiles")
                    .select("*")
                    .eq("id", user_id)
                    .limit(1)
                    .execute()
                )

                profile_rows = profile_response.data or []

                profile = (
                    profile_rows[0]
                    if profile_rows
                    else {}
                )

                # Seller name
                submission["submitter_name"] = (
                    submission.get("submitter_name")
                    if submission.get("submitter_name") != "Unknown user"
                    else (
                        profile.get("full_name")
                        or profile.get("fullname")
                        or "Unknown user"
                    )
                )

                # Account type
                submission["submitter_account_type"] = (
                    profile.get("account_type")
                    or submission.get("submitter_account_type")
                )

                # Phone number
                if submission.get("submitter_phone") == "Not available":

                    if submission["submitter_account_type"] == "business":

                        submission["submitter_phone"] = (
                            profile.get("business_phone")
                            or profile.get("phone")
                            or "Not available"
                        )

                    else:

                        submission["submitter_phone"] = (
                            profile.get("phone")
                            or "Not available"
                        )

                # Business name
                if submission["submitter_account_type"] == "business":

                    submission["business_name"] = (
                        submission.get("business_name")
                        or profile.get("business_name")
                        or ""
                    )

                    # Seller's town
                    submission["submitter_location"] = (
                        submission.get("submitter_location")
                        or profile.get("business_town")
                        or ""
                    )

            except Exception as profile_error:

                print(
                    "ADMIN PROFILE LOOKUP ERROR:",
                    repr(profile_error)
                )

            # =========================================
            # GET EMAIL FROM SUPABASE AUTH
            # =========================================

            if submission["submitter_email"] == "Not available":

                try:

                    user_response = (
                        supabase.auth.admin.get_user_by_id(
                            user_id
                        )
                    )

                    auth_user = getattr(
                        user_response,
                        "user",
                        None
                    )

                    if auth_user:

                        submission["submitter_email"] = (
                            getattr(
                                auth_user,
                                "email",
                                None
                            )
                            or "Not available"
                        )

                except Exception as auth_error:

                    print(
                        "ADMIN AUTH USER LOOKUP ERROR:",
                        repr(auth_error)
                    )

        # =========================================
        # RETURN SUBMISSIONS TO ADMIN DASHBOARD
        # =========================================

        return jsonify({
            "success": True,
            "submissions": submissions
        })

    except Exception as e:

        print(
            "ADMIN SUBMISSIONS ERROR:",
            repr(e)
        )

        return jsonify({
            "error": "Unable to load submissions."
        }), 500


# ================= ADMIN: APPROVE SUBMISSION =================

@app.route(
    "/admin/submissions/<int:submission_id>/approve",
    methods=["POST"]
)
def approve_submission(submission_id):

    if not session.get("logged_in"):
        return jsonify({"success": False, "error": "Unauthorized"}), 403

    try:
        result = (
            supabase.table("post_submissions")
            .select("*")
            .eq("id", submission_id)
            .single()
            .execute()
        )

        submission = result.data

        if not submission:
            return jsonify({
                "success": False,
                "error": "Submission not found."
            }), 404

        if submission.get("status") != "pending":
            return jsonify({
                "success": False,
                "error": "This submission has already been processed."
            }), 400

        post_type = submission.get("post_type") or "normal"
        is_sponsored = post_type == "sponsored"
        is_featured = post_type == "featured"
        
        # Normal vehicle listing expiry
        category = (submission.get("category") or "").lower().strip()

        vehicle_categories = {
            "car",
            "motobike",
            "motorbike",
            "truck"
        }

        listing_expires_at = None

        if post_type == "normal" and category in vehicle_categories:

            duration_days = {
                "7_days": 7,
                "1_month": 30
            }.get(submission.get("listing_duration"))

            if duration_days is None:
                return jsonify({
                    "success": False,
                    "error": "Select a valid listing duration before approval."
                }), 400

            listing_expires_at = (
                datetime.utcnow() + timedelta(days=duration_days)
            ).isoformat() + "Z"

        images = submission.get("image_urls") or []
        if not isinstance(images, list):
            images = []

        # Calculate promotion expiry correctly.
        sponsored_until = None

        if is_sponsored:
            duration = submission.get("promotion_duration")

            duration_days = {
                "24_hours": 1,
                "3_days": 3,
                "7_days": 7,
                "1_month": 30
            }.get(duration)

            if duration_days:
                sponsored_until = (
                    datetime.utcnow() + timedelta(days=duration_days)
                ).isoformat()

        post_data = {
            "submission_id": submission_id,
            "user_id": submission.get("user_id"),
                # Seller information
            "account_type": submission.get("account_type"),
            "submitter_name": submission.get("submitter_name"),
            "submitter_phone": submission.get("submitter_phone"),
            "submitter_email": submission.get("submitter_email"),
            "business_name": submission.get("business_name"),
            "submitter_location": submission.get("submitter_location"),
            "title": submission.get("title"),
            "category": submission.get("category"),
            "description": submission.get("description"),
            "image_url": images[0] if images else None,
            "image_urls": images,
            "post_type": post_type,
            "sale_method": submission.get("sale_method"),
            "listing_duration": submission.get("listing_duration"),
            "listing_expires_at": listing_expires_at,
            "commission_agreed": submission.get("commission_agreed") or False,
            "likes": 0,
            "views": 0,
            "is_featured": is_featured,
            "is_sponsored": is_sponsored,
            "sponsored_until": sponsored_until,
            "ad_clicks": 0,
            "ad_views": 0,
            "ad_earnings": 0
        }

        # Transfer extra fields added by the submission form.
        extra_fields = (

             # General listing details
            "price",
            "location",
            "condition",

            # Vehicle details
            "vehicle_type",
            "vehicle_year",
            "mileage",
            "fuel",
            "transmission",
      
            # Accessories
            "product_name",
            "accessory_type",
            "accessory_brand",
            "compatible_vehicle",
            "accessory_condition",

            # Spare parts
            "part_name",
            "part_type",
            "part_make",
            "compatible_model",
            "part_year",
            "part_number",
            "part_condition",
            
            # Other existing product details
            "brand",
            "compatibility"
        )

        for field in extra_fields:
            if field in submission:
                post_data[field] = submission[field]

        # Publish the post first.
        published = (
            supabase.table("posts")
            .insert(post_data)
            .execute()
        )

        if not published.data:
            return jsonify({
                "success": False,
                "error": "Unable to publish the post."
            }), 500

        # Mark the submission approved only after publishing succeeds.
        supabase.table("post_submissions").update({
            "status": "approved"
        }).eq("id", submission_id).execute()

        return jsonify({
            "success": True,
            "message": "Post approved and published.",
            "post": published.data[0]
        })

    except Exception as e:
        print("APPROVE SUBMISSION ERROR:", repr(e))
        return jsonify({
            "success": False,
            "error": "Unable to approve this submission. Check the server logs."
        }), 500

# =========================================================
# ADMIN - REJECT SUBMISSION
# =========================================================

@app.route(
    "/admin/submissions/<int:submission_id>/reject",
    methods=["POST"]
)
def reject_submission(submission_id):

    if not session.get("logged_in"):
        return jsonify({
            "error": "Unauthorized"
        }), 403

    try:

        # Make sure submission exists
        response = (
            supabase
            .table("post_submissions")
            .select("id,status")
            .eq("id", submission_id)
            .single()
            .execute()
        )

        submission = response.data

        if not submission:
            return jsonify({
                "error": "Submission not found."
            }), 404

        if submission.get("status") != "pending":
            return jsonify({
                "error": "This submission has already been processed."
            }), 400

        # Mark as rejected
        (
            supabase
            .table("post_submissions")
            .update({
                "status": "rejected"
            })
            .eq("id", submission_id)
            .execute()
        )

        return jsonify({
            "success": True,
            "message": "Submission rejected."
        })

    except Exception as e:

        print(
            "REJECT SUBMISSION ERROR:",
            e
        )

        return jsonify({
            "error": str(e)
        }), 500

# =========================================================
# ADMIN - RENEW NORMAL VEHICLE LISTING
# =========================================================

@app.route(
    "/admin/listings/<int:post_id>/renew",
    methods=["POST"]
)
def admin_renew_listing(post_id):

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    duration = request.form.get("duration", "").strip()

    durations = {
        "7_days": 7,
        "1_month": 30
    }

    if duration not in durations:
        return jsonify({
            "success": False,
            "error": "Select 7 days or 1 month."
        }), 400

    try:
        response = (
            supabase.table("posts")
            .select("*")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not response.data:
            return jsonify({
                "success": False,
                "error": "Listing not found."
            }), 404

        post = response.data[0]

        category = (
            post.get("category") or ""
        ).lower().strip()

        post_type = (
            post.get("post_type") or "normal"
        ).lower().strip()

        vehicle_categories = {
            "car", "truck", "motobike", "motorbike"
        }

        if (
            category not in vehicle_categories
            or post_type != "normal"
            or post.get("is_sponsored")
            or post.get("is_featured")
        ):
            return jsonify({
                "success": False,
                "error": (
                    "Only normal vehicle listings "
                    "can be renewed here."
                )
            }), 400

        now = datetime.now(timezone.utc)
        base_date = now

        expires_at = post.get("listing_expires_at")

        if expires_at:
            existing_expiry = datetime.fromisoformat(
                expires_at.replace("Z", "+00:00")
            )

            if existing_expiry.tzinfo is None:
                existing_expiry = existing_expiry.replace(
                    tzinfo=timezone.utc
                )

            if existing_expiry > now:
                base_date = existing_expiry

        new_expiry = base_date + timedelta(
            days=durations[duration]
        )

        updated = (
            supabase.table("posts")
            .update({
                "listing_expires_at": new_expiry.isoformat(),
                "listing_duration": duration
            })
            .eq("id", post_id)
            .execute()
        )

        if not updated.data:
            return jsonify({
                "success": False,
                "error": "Unable to update the listing."
            }), 500

        return jsonify({
            "success": True,
            "message": "Listing renewed successfully.",
            "post_id": post_id,
            "listing_expires_at": new_expiry.isoformat(),
            "listing_duration": duration
        })

    except Exception as e:
        print("ADMIN RENEWAL ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to renew the listing."
        }), 500    

# =========================================================
# ADMIN - LISTING ACTIVITY
# =========================================================

@app.route("/admin/listing-activity")
def admin_listing_activity():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:
        now = datetime.now(timezone.utc)

        response = (
            supabase.table("posts")
            .select("*")
            .eq("post_type", "normal")
            .in_("category", [
                "car",
                "truck",
                "motobike",
                "motorbike"
            ])
            .order("created_at", desc=True)
            .execute()
        )

        listings = []

        for post in response.data or []:

            # Keep Sponsored and Featured out of this panel.
            if post.get("is_sponsored") or post.get("is_featured"):
                continue

            expires_at = post.get("listing_expires_at")
            status = "active"

            if expires_at:
                expiry = datetime.fromisoformat(
                    expires_at.replace("Z", "+00:00")
                )

                if expiry.tzinfo is None:
                    expiry = expiry.replace(
                        tzinfo=timezone.utc
                    )

                if expiry <= now:
                    status = "expired"

            post["listing_status"] = status
            post["can_renew"] = True

            listings.append(post)

        return jsonify({
            "success": True,
            "listings": listings,
            "total": len(listings),
            "active": sum(
                p["listing_status"] == "active"
                for p in listings
            ),
            "expired": sum(
                p["listing_status"] == "expired"
                for p in listings
            )
        })

    except Exception as e:
        print("ADMIN LISTING ACTIVITY ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to load listing activity."
        }), 500
        
                
# ================= HOME =================
@app.route('/')
@app.route('/home')
def home():

    print("HOMEPAGE SESSION:", dict(session))

    return render_template(
        'index.html',
        logged_in=session.get('user_logged_in', False),
        full_name=session.get("full_name")
    )

    
# ================= USER LOGOUT =================
@app.route("/user/logout")
def user_logout():

    supabase.auth.sign_out()

    session.pop("user_logged_in", None)
    session.pop("user_id", None)
    session.pop("email", None)
    session.pop("full_name", None)
    session.pop("account_type", None)

    flash("You have been logged out.", "success")

    return redirect(url_for("home"))


# ================= USER PROFILE =================
@app.route("/profile")
def profile():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    try:

        # ================= GET PROFILE =================

        profile_response = (
            supabase
            .table("profiles")
            .select("*")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )

        profile_data = (
            profile_response.data[0]
            if profile_response.data
            else {}
        )

        # ================= COUNT POSTS =================

        posts_response = (
            supabase
            .table("posts")
            .select("id")
            .eq("user_id", user_id)
            .execute()
        )

        posts_count = (
            len(posts_response.data)
            if posts_response.data
            else 0
        )

        # ================= COUNT FOLLOWERS =================

        followers_response = (
            supabase
            .table("follows")
            .select("id")
            .eq("following_id", user_id)
            .execute()
        )

        followers_count = (
            len(followers_response.data)
            if followers_response.data
            else 0
        )

        # ================= COUNT FOLLOWING =================

        following_response = (
            supabase
            .table("follows")
            .select("id")
            .eq("follower_id", user_id)
            .execute()
        )

        following_count = (
            len(following_response.data)
            if following_response.data
            else 0
        )

        # ================= PROFILE INFORMATION =================

        full_name = (
            profile_data.get("full_name")
            or session.get("full_name")
            or "MOTTECK User"
        )

        email = (
            session.get("email")
            or ""
        )

        account_type = (
            profile_data.get("account_type")
            or session.get("account_type")
            or "individual"
        )

        profile_picture = profile_data.get(
            "profile_image"
        )

        return render_template(
            "profile.html",

            full_name=full_name,

            email=email,

            account_type=account_type,

            profile_picture=profile_picture,

            posts_count=posts_count,

            followers_count=followers_count,

            following_count=following_count
        )

    except Exception as e:

        print(
            "PROFILE PAGE ERROR:",
            repr(e)
        )

        flash(
            "We couldn't load your profile right now.",
            "error"
        )

        return redirect(url_for("home"))
    
# ================= PUBLIC PROFILE =================
@app.route('/profile/<user_id>')
def public_profile(user_id):
    try:
        # =========================================
        # GET PROFILE
        # =========================================
        profile_response = (
            supabase
            .table("profiles")
            .select("*")
            .eq("id", user_id)
            .execute()
        )

        if not profile_response.data:
            return "Profile not found", 404

        profile = profile_response.data[0]

        # =========================================
        # GET USER POSTS
        # =========================================
        posts_response = (
            supabase
            .table("posts")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )

        all_posts = posts_response.data or []

        # =========================================
        # ONLY SHOW ACTIVE PUBLIC LISTINGS
        # =========================================
        now = datetime.now(timezone.utc)

        active_posts = [
            post for post in all_posts
            if is_public_listing_active(post, now)
        ]

        # =========================================
        # ENRICH POSTS WITH PROFILE INFORMATION
        # =========================================
        viewer_id = session.get("user_id")

        active_posts = enrich_posts_with_profiles(
            active_posts,
            viewer_id
        )

        # =========================================
        # FOLLOWER COUNT
        # =========================================
        followers_response = (
            supabase
            .table("follows")
            .select("id", count="exact")
            .eq("following_id", user_id)
            .execute()
        )

        followers_count = followers_response.count or 0

        # =========================================
        # FOLLOWING COUNT
        # =========================================
        following_response = (
            supabase
            .table("follows")
            .select("id", count="exact")
            .eq("follower_id", user_id)
            .execute()
        )

        following_count = following_response.count or 0

        # =========================================
        # CHECK IF CURRENT VIEWER FOLLOWS THIS USER
        # =========================================
        is_following = False

        if viewer_id and str(viewer_id) != str(user_id):

            follow_response = (
                supabase
                .table("follows")
                .select("id")
                .eq("follower_id", viewer_id)
                .eq("following_id", user_id)
                .execute()
            )

            is_following = bool(follow_response.data)

        # =========================================
        # DISPLAY NAME
        # =========================================
        if (
            profile.get("account_type") == "business"
            and profile.get("business_name")
        ):
            display_name = profile.get("business_name")

        else:
            display_name = (
                profile.get("full_name")
                or "MOTTECK User"
            )

        # =========================================
        # RENDER PUBLIC PROFILE
        # =========================================
        return render_template(
            "public_profile.html",
            profile=profile,
            display_name=display_name,
            posts=active_posts,
            posts_count=len(active_posts),
            followers_count=followers_count,
            following_count=following_count,
            is_following=is_following,
            viewer_id=viewer_id
        )

    except Exception as e:
        print("PUBLIC PROFILE ERROR:", repr(e))
        return "Unable to load profile", 500
        
# ================= PROFILE PHOTO UPLOAD =================

@app.route("/upload-profile-picture", methods=["POST"])
def upload_profile_picture():

    # User must be logged in
    if not session.get("user_logged_in") or not session.get("user_id"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")
    profile_photo = request.files.get("profile_photo")

    # Make sure a file was selected
    if not profile_photo or not profile_photo.filename:
        flash("Please choose a profile photo.", "error")
        return redirect(url_for("profile"))

    # Allowed image extensions
    allowed_extensions = {"jpg", "jpeg", "png", "webp"}
    filename = profile_photo.filename.lower()

    if "." not in filename:
        flash("Invalid image file.", "error")
        return redirect(url_for("profile"))

    extension = filename.rsplit(".", 1)[1]

    if extension not in allowed_extensions:
        flash(
            "Please upload a JPG, JPEG, PNG or WEBP image.",
            "error"
        )
        return redirect(url_for("profile"))

    try:
        # ================= CLOUDFLARE R2 UPLOAD =================

        profile_photo.seek(0)

        profile_image_key = (
            f"motteck/profiles/{uuid.uuid4().hex}.{extension}"
        )

        content_type = (
            profile_photo.mimetype or "image/jpeg"
        )

        r2_client.upload_fileobj(
            profile_photo,
            R2_BUCKET_NAME,
            profile_image_key,
            ExtraArgs={"ContentType": content_type}
        )

        # Build the publicly accessible image URL
        public_base_url = os.environ.get(
            "R2_PUBLIC_BASE_URL", ""
        ).rstrip("/")

        if not public_base_url:
            app.logger.error(
                "R2_PUBLIC_BASE_URL is missing from environment variables."
            )
            flash(
                "Photo storage is not fully configured. Please contact support.",
                "error"
            )
            return redirect(url_for("profile"))

        profile_image_url = (
            f"{public_base_url}/{profile_image_key}"
        )

        # ================= SAVE TO PROFILE =================

        update_response = (
            supabase
            .table("profiles")
            .update({
                "profile_image": profile_image_url
            })
            .eq("id", user_id)
            .execute()
        )

        if not update_response.data:
            app.logger.error(
                "Profile photo database update returned no rows for user %s",
                user_id
            )

            flash(
                "Your photo uploaded but could not be saved to your profile.",
                "error"
            )
            return redirect(url_for("profile"))

        flash(
            "Your profile photo has been updated successfully!",
            "success"
        )

        return redirect(url_for("profile"))

    except Exception:
        app.logger.exception("Cloudflare R2 profile photo upload failed")

        flash(
            "We couldn't update your profile photo. Please try again.",
            "error"
        )

        return redirect(url_for("profile"))

    
# ================= USER SETTINGS =================
@app.route("/settings")
def settings():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    return render_template(
        "settings.html",
        full_name=session.get("full_name"),
        email=session.get("email"),
        account_type=session.get("account_type")
    )

# ================= STATIC PAGES =================
@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/spare_part')
def spare_part():
    return render_template(
        'spare_part.html',
        logged_in=session.get('logged_in', False)
    )


@app.route('/car')
def car():
    return render_template(
        'car.html',
        logged_in=session.get('logged_in', False)
    )


@app.route('/truck')
def truck():
    return render_template(
        'truck.html',
        logged_in=session.get('logged_in', False)
    )


@app.route('/motobike')
def motobike():
    return render_template(
        'motobike.html',
        logged_in=session.get('logged_in', False)
    )


@app.route('/accessorie')
def accessorie():
    return render_template(
        'accessorie.html',
        logged_in=session.get('logged_in', False)
    )


@app.route("/sell-on-motteck")
def sell_on_motteck():
    return render_template("sell_on_motteck.html")

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')


@app.route('/term')
def term():
    return render_template('term.html')

@app.route('/partner_with_us')
def partner_with_us():
    return render_template('partner_with_us.html')


@app.route('/advertise')
def advertise():
    return render_template('advertise.html')


@app.route('/cookies')
def cookies():
    return render_template('cookies.html')

@app.route("/payment-success")
# ================= ADMIN LOGIN =================
@app.route('/login-goodwill254@', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def login():

    ip = get_remote_address()

    if ip in FAILED_ATTEMPTS:
        if FAILED_ATTEMPTS[ip]["locked_until"] > time.time():
            return render_template(
                "admin.html",
                error="Too many attempts. Try later.",
                recaptcha_site_key=os.getenv("RECAPTCHA_SITE_KEY")
            )

    if request.method == "POST":

        username = request.form["username"]
        password = request.form["password"]
        recaptcha_token = request.form.get("g-recaptcha-response")

        if not verify_recaptcha(recaptcha_token):
            return render_template(
                "admin.html",
                error="reCAPTCHA expired or was already used. Please complete the reCAPTCHA again.",
                recaptcha_site_key=os.getenv("RECAPTCHA_SITE_KEY")
            )

        if username == ADMIN_USER and bcrypt.checkpw(
            password.encode(),
            ADMIN_PASS_HASH
        ):
            session["logged_in"] = True
            FAILED_ATTEMPTS.pop(ip, None)
            return redirect(url_for("admin_dashboard"))

        FAILED_ATTEMPTS.setdefault(
            ip,
            {"count": 0, "locked_until": 0}
        )

        FAILED_ATTEMPTS[ip]["count"] += 1

        if FAILED_ATTEMPTS[ip]["count"] >= 5:
            FAILED_ATTEMPTS[ip]["locked_until"] = time.time() + LOCK_TIME

        return render_template(
            "admin.html",
            error="Invalid login",
            recaptcha_site_key=os.getenv("RECAPTCHA_SITE_KEY")
        )

    return render_template(
        "admin.html",
        recaptcha_site_key=os.getenv("RECAPTCHA_SITE_KEY")
    )

@app.route("/logout")
def logout():
    session.pop("logged_in", None)
    return redirect(url_for("login"))

# ================= FORGOT PASSWORD =================
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():

    if request.method == "POST":

        email = request.form.get("email", "").strip()

        if not email:
            flash("Please enter your email address.", "error")
            return redirect(url_for("forgot_password"))

        try:
            supabase.auth.reset_password_for_email(
                email,
                options={
                    "redirect_to": url_for(
                        "reset_password",
                        _external=True
                    )
                }
            )

            flash(
                "If an account exists with that email, a password reset link has been sent.",
                "success"
            )

            return redirect(url_for("login_user"))

        except Exception as e:
            print("PASSWORD RESET ERROR:", str(e))

            flash(
                "Unable to send the password reset email. Please try again.",
                "error"
            )

    return render_template("forgot_password.html")

# ================= PASSWORD RECOVERY CONFIRM =================
@app.route("/auth/confirm")
def auth_confirm():

    token_hash = request.args.get("token_hash")
    auth_type = request.args.get("type")

    if not token_hash or auth_type != "recovery":
        flash(
            "This password reset link is invalid or has expired.",
            "error"
        )
        return redirect(url_for("forgot_password"))

    try:

        response = supabase.auth.verify_otp({
            "token_hash": token_hash,
            "type": "recovery"
        })

        session_data = response.session

        if not session_data:
            flash(
                "This password reset link is invalid or has expired.",
                "error"
            )
            return redirect(url_for("forgot_password"))

        # Store the recovery session in the server-side Flask session.
        session["password_reset_access_token"] = (
            session_data.access_token
        )

        session["password_reset_refresh_token"] = (
            session_data.refresh_token
        )

        session["password_reset_user_id"] = (
            session_data.user.id
        )

        return redirect(url_for("reset_password"))

    except Exception as e:

        print(
            "PASSWORD RECOVERY CONFIRM ERROR:",
            repr(e)
        )

        flash(
            "This password reset link is invalid or has expired.",
            "error"
        )

        return redirect(url_for("forgot_password"))

# ================= RESET PASSWORD =================
@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():

    # User must arrive here through a valid password recovery link.
    if not session.get("password_reset_user_id"):
        flash(
            "Please request a new password reset link.",
            "error"
        )
        return redirect(url_for("forgot_password"))

    if request.method == "POST":

        password = request.form.get("password", "")
        confirm_password = request.form.get(
            "confirm_password",
            ""
        )

        if not password or not confirm_password:

            flash(
                "Please fill in both password fields.",
                "error"
            )

            return redirect(url_for("reset_password"))

        if len(password) < 6:

            flash(
                "Your password must be at least 6 characters long.",
                "error"
            )

            return redirect(url_for("reset_password"))

        if password != confirm_password:

            flash(
                "Passwords do not match.",
                "error"
            )

            return redirect(url_for("reset_password"))

        try:

            access_token = session.get(
                "password_reset_access_token"
            )

            refresh_token = session.get(
                "password_reset_refresh_token"
            )

            if not access_token or not refresh_token:

                flash(
                    "Your password reset session has expired. "
                    "Please request a new reset link.",
                    "error"
                )

                return redirect(url_for("forgot_password"))

            # Restore the Supabase recovery session.
            supabase.auth.set_session(
                access_token,
                refresh_token
            )

            # Update password.
            supabase.auth.update_user({
                "password": password
            })

            # Remove the recovery session immediately.
            session.pop(
                "password_reset_access_token",
                None
            )

            session.pop(
                "password_reset_refresh_token",
                None
            )

            session.pop(
                "password_reset_user_id",
                None
            )

            # Make sure the user is NOT left logged in
            # after changing their password.
            session.pop("user_logged_in", None)
            session.pop("user_id", None)
            session.pop("email", None)
            session.pop("full_name", None)
            session.pop("account_type", None)

            flash(
                "Your password has been changed successfully. "
                "Please log in with your new password.",
                "success"
            )

            return redirect(url_for("login_user"))

        except Exception as e:

            print(
                "PASSWORD UPDATE ERROR:",
                repr(e)
            )

            flash(
                "Unable to update your password. "
                "Please request a new reset link and try again.",
                "error"
            )

            return redirect(url_for("reset_password"))

    return render_template("reset_password.html")


        
 # =================  GOOGLE CALLBACK =================

@app.route("/auth/callback")
def google_callback():
    try:
        code = request.args.get("code")

        if not code:
            return "Google login failed: no authorization code received.", 400

        # Exchange Google authorization code for Supabase session
        auth_response = supabase.auth.exchange_code_for_session({
            "auth_code": code
        })

        supabase_session = auth_response.session

        if not supabase_session:
            return "Google login failed: no session returned.", 400

        user = supabase_session.user

        if not user:
            return "Google login failed: no user returned.", 400

        email = user.email

        if not email:
            return "Google login failed: no email returned.", 400

        # ================= GOOGLE USER METADATA =================

        metadata = user.user_metadata or {}

        # Handle metadata returned as a JSON string
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except (json.JSONDecodeError, TypeError):
                metadata = {}

        # Ensure metadata is a dictionary
        if not isinstance(metadata, dict):
            metadata = {}

        full_name = (
            metadata.get("full_name")
            or metadata.get("name")
            or email.split("@")[0]
        )

        profile_image = (
            metadata.get("avatar_url")
            or metadata.get("picture")
            or None
        )

        # ================= CHECK EXISTING PROFILE =================

        profile_response = (
            supabase.table("profiles")
            .select("id, full_name, account_type")
            .eq("id", str(user.id))
            .execute()
        )

        profiles = profile_response.data or []

        # ================= EXISTING USER =================

        if profiles:
            profile = profiles[0]

            session["user_logged_in"] = True
            session["user_id"] = str(user.id)
            session["email"] = email
            session["full_name"] = profile.get("full_name") or full_name
            session["account_type"] = profile.get("account_type")

            session.pop("google_user_id", None)
            session.pop("google_email", None)
            session.pop("google_full_name", None)
            session.pop("google_profile_image", None)

            return redirect(url_for("home"))

        # ================= NEW GOOGLE USER =================

        session["google_user_id"] = str(user.id)
        session["google_email"] = email
        session["google_full_name"] = full_name
        session["google_profile_image"] = profile_image

        return redirect(url_for("choose_account_type"))

    except Exception as e:
        print("GOOGLE CALLBACK ERROR:", repr(e))
        traceback.print_exc()

        return (
            "Google registration failed. Please try again.",
            500
        )

# =========================================================
# COMPLETE GOOGLE REGISTRATION
# =========================================================

@app.route("/choose-account-type", methods=["GET", "POST"])
def choose_account_type():

    # =====================================================
    # CHECK GOOGLE REGISTRATION SESSION
    # =====================================================

    if not session.get("google_user_id"):
        flash("Please continue with Google first.", "error")
        return redirect(url_for("register"))

    user_id = session.get("google_user_id")
    email = session.get("google_email")
    full_name = session.get("google_full_name")
    profile_image = session.get("google_profile_image")

    if not user_id or not email:
        flash("Google account information is incomplete.", "error")
        return redirect(url_for("register"))

    # =====================================================
    # BUSINESS CATEGORY PERMISSIONS
    # =====================================================

    category_permissions = {
        "car_dealer": [
            "car",
            "truck"
        ],
        "truck_dealer": [
            "truck"
        ],
        "motorcycle_dealer": [
            "motobike"
        ],
        "spare_parts": [
            "spare_part",
            "accessorie"
        ]
    }

    if request.method == "POST":

        # =================================================
        # ACCOUNT TYPE
        # =================================================

        account_type = request.form.get(
            "account_type", ""
        ).strip().lower()

        if account_type not in ["individual", "business"]:

            flash("Please choose a valid account type.", "error")
            return redirect(url_for("choose_account_type"))

        # =================================================
        # INDIVIDUAL INFORMATION
        # =================================================

        individual_phone = request.form.get(
            "individual_phone", ""
        ).strip()

        individual_location = request.form.get(
            "individual_location", ""
        ).strip()

        # =================================================
        # BUSINESS INFORMATION
        # =================================================

        business_name = request.form.get(
            "business_name", ""
        ).strip()

        business_category = request.form.get(
            "business_category", ""
        ).strip()

        business_representative = request.form.get(
            "business_representative", ""
        ).strip()

        business_phone = request.form.get(
            "business_phone", ""
        ).strip()

        business_location = request.form.get(
            "business_location", ""
        ).strip()

        business_town = request.form.get(
            "business_town", ""
        ).strip()

        business_description = request.form.get(
            "business_description", ""
        ).strip()

        business_years = request.form.get(
            "business_years", ""
        ).strip()

        business_website = request.form.get(
            "business_website", ""
        ).strip()

        business_social_media = request.form.get(
            "business_social_media", ""
        ).strip()

        selected_categories = request.form.getlist(
            "allowed_categories"
        )

        allowed_categories = []

        # =================================================
        # INDIVIDUAL VALIDATION
        # =================================================

        if account_type == "individual":

            if not individual_phone:

                flash("Please enter your phone number.", "error")
                return redirect(url_for("choose_account_type"))

            if not individual_location:

                flash("Please enter your location.", "error")
                return redirect(url_for("choose_account_type"))

        # =================================================
        # BUSINESS VALIDATION
        # =================================================

        if account_type == "business":

            if not business_name:

                flash("Please enter your business name.", "error")
                return redirect(url_for("choose_account_type"))

            if business_category not in category_permissions:

                flash("Please choose a valid business category.", "error")
                return redirect(url_for("choose_account_type"))

            if not business_representative:

                flash(
                    "Please enter the business owner or representative.",
                    "error"
                )
                return redirect(url_for("choose_account_type"))

            if not business_phone:

                flash("Please enter your business phone number.", "error")
                return redirect(url_for("choose_account_type"))

            if not business_location:

                flash("Please enter your physical business location.", "error")
                return redirect(url_for("choose_account_type"))

            if not business_town:

                flash("Please enter your town or city.", "error")
                return redirect(url_for("choose_account_type"))

            if not business_description:

                flash("Please describe your business.", "error")
                return redirect(url_for("choose_account_type"))

            if not business_years:

                flash(
                    "Please tell us how long the business has operated.",
                    "error"
                )
                return redirect(url_for("choose_account_type"))

            # ---------------------------------------------
            # VALIDATE POSTING CATEGORIES
            # ---------------------------------------------

            permitted_categories = category_permissions[
                business_category
            ]

            # Remove duplicates while preserving order

            selected_categories = list(
                dict.fromkeys(selected_categories)
            )

            # Reject categories not allowed for this business

            if any(
                category not in permitted_categories
                for category in selected_categories
            ):

                flash(
                    "One or more selected posting categories are not allowed.",
                    "error"
                )
                return redirect(url_for("choose_account_type"))

            if not selected_categories:

                flash(
                    "Please select at least one category your business deals in.",
                    "error"
                )
                return redirect(url_for("choose_account_type"))

            allowed_categories = selected_categories

        # =================================================
        # CREATE MOTTECK PROFILE
        # =================================================

        try:

            # ---------------------------------------------
            # CHECK PROFILE DOES NOT ALREADY EXIST
            # ---------------------------------------------

            existing_profile = (
                supabase
                .table("profiles")
                .select("id")
                .eq("id", user_id)
                .execute()
            )

            if existing_profile.data:

                flash(
                    "Your MOTTECK account already exists. Please log in.",
                    "error"
                )

                return redirect(url_for("login_user"))

            # ---------------------------------------------
            # BASE PROFILE DATA
            # ---------------------------------------------

            profile_data = {
                "id": user_id,
                "full_name": full_name,
                "account_type": account_type,
                "allowed_categories": allowed_categories,
                "is_verified": False
            }

            # ---------------------------------------------
            # GOOGLE PROFILE IMAGE
            # ---------------------------------------------

            if profile_image:

                profile_data["profile_image"] = profile_image

            # ---------------------------------------------
            # INDIVIDUAL PROFILE DATA
            # ---------------------------------------------

            if account_type == "individual":

                profile_data.update({

                    "phone": individual_phone,

                    "business_location": individual_location

                })

            # ---------------------------------------------
            # BUSINESS PROFILE DATA
            # ---------------------------------------------

            if account_type == "business":

                profile_data.update({

                    "business_name": business_name,

                    "business_category": business_category,

                    "business_representative": business_representative,

                    "business_phone": business_phone,

                    "business_location": business_location,

                    "business_town": business_town,

                    "business_description": business_description,

                    "business_years": business_years,

                    "business_website": business_website or None,

                    "business_social_media": business_social_media or None

                })

            # ---------------------------------------------
            # SAVE PROFILE TO SUPABASE
            # ---------------------------------------------

            profile_response = (
                supabase
                .table("profiles")
                .insert(profile_data)
                .execute()
            )

            if not profile_response.data:

                flash(
                    "Your MOTTECK profile could not be created. Please try again.",
                    "error"
                )

                return redirect(url_for("choose_account_type"))

            # =================================================
            # CREATE NORMAL MOTTECK LOGIN SESSION
            # =================================================

            session["user_logged_in"] = True

            session["user_id"] = user_id

            session["email"] = email

            session["full_name"] = full_name

            session["account_type"] = account_type

            # =================================================
            # CLEAR TEMPORARY GOOGLE REGISTRATION INFORMATION
            # =================================================

            session.pop("google_user_id", None)

            session.pop("google_email", None)

            session.pop("google_full_name", None)

            session.pop("google_profile_image", None)

            # =================================================
            # REGISTRATION SUCCESS
            # =================================================

            flash(
                "Welcome to MOTTECK! Your account has been created successfully.",
                "success"
            )

            print("GOOGLE REGISTRATION SUCCESS:", email)
            print("GOOGLE ACCOUNT TYPE:", account_type)

            return redirect(url_for("home"))

        except Exception as e:

            print("GOOGLE PROFILE CREATION ERROR:", repr(e))

            flash(
                "We couldn't complete your MOTTECK registration. Please try again.",
                "error"
            )

            return redirect(url_for("choose_account_type"))

    # =====================================================
    # DISPLAY ACCOUNT TYPE PAGE
    # =====================================================

    return render_template("choose_account_type.html")


# =========================================================
# ALLOWED BANNER PLACEMENTS
# =========================================================

BANNER_PLACEMENTS = {
    "homepage",
    "car",
    "motobike",
    "truck",
    "spare_part",
    "accessorie"
}


# =========================================================
# CREATE BANNER ADVERTISEMENT
# CLOUDFLARE R2 + SUPABASE
# =========================================================

@app.route("/admin/banners/create", methods=["POST"])
def create_banner():

    # ADMIN AUTHENTICATION
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    try:
        # -----------------------------------------
        # GET FORM INFORMATION
        # -----------------------------------------

        business_name = request.form.get("business_name", "").strip()
        business_category = request.form.get("business_category", "").strip()
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()

        button_text = request.form.get("button_text", "Learn More").strip()
        business_phone = request.form.get("business_phone", "").strip()
        destination_url = request.form.get("destination_url", "").strip()
        whatsapp_number = request.form.get("whatsapp_number", "").strip()

        start_date = request.form.get("start_date", "").strip()
        expiry_date = request.form.get("expiry_date", "").strip()

        status = request.form.get("status", "draft").strip().lower()

        image_file = request.files.get("image")

        # -----------------------------------------
        # VALIDATE REQUIRED FIELDS
        # -----------------------------------------

        if not all([
            business_name,
            business_category,
            title,
            description,
            start_date,
            expiry_date
        ]):
            flash("Please complete all required banner fields.", "error")
            return redirect(url_for("admin_dashboard"))

        if not image_file or not image_file.filename:
            flash("Please upload a banner image.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # VALIDATE IMAGE
        # -----------------------------------------

        allowed_extensions = {"jpg", "jpeg", "png", "webp"}

        filename = image_file.filename.lower()

        if "." not in filename:
            flash("Invalid banner image file.", "error")
            return redirect(url_for("admin_dashboard"))

        extension = filename.rsplit(".", 1)[1]

        if extension not in allowed_extensions:
            flash("Upload a JPG, JPEG, PNG or WEBP banner image.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # VALIDATE PLACEMENTS
        # -----------------------------------------

        placements = [
            value.strip().lower()
            for value in request.form.getlist("placements")
            if value.strip()
        ]

        placements = [
            "accessorie" if value == "accessories" else value
            for value in placements
        ]

        placements = list(dict.fromkeys(placements))

        if not placements:
            flash("Select at least one advertisement placement.", "error")
            return redirect(url_for("admin_dashboard"))

        invalid_placements = [
            value for value in placements
            if value not in BANNER_PLACEMENTS
        ]

        if invalid_placements:
            flash("One or more selected banner placements are invalid.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # VALIDATE DATES
        # -----------------------------------------

        try:
            start = date.fromisoformat(start_date)
            expiry = date.fromisoformat(expiry_date)

        except ValueError:
            flash("Please enter valid campaign dates.", "error")
            return redirect(url_for("admin_dashboard"))

        if expiry < start:
            flash("Expiry date cannot be earlier than start date.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # VALIDATE STATUS
        # -----------------------------------------

        if status not in ["draft", "active"]:
            status = "draft"

        # -----------------------------------------
        # VALIDATE DESTINATION URL
        # -----------------------------------------

        if destination_url and not destination_url.startswith(
            ("http://", "https://")
        ):
            flash("Enter a valid advertisement destination URL.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # CHECK R2 CONFIGURATION
        # -----------------------------------------

        public_base_url = os.environ.get(
            "R2_PUBLIC_BASE_URL", ""
        ).rstrip("/")

        if not all([
            R2_ACCOUNT_ID,
            R2_ACCESS_KEY_ID,
            R2_SECRET_ACCESS_KEY,
            R2_BUCKET_NAME,
            R2_ENDPOINT,
            public_base_url
        ]):
            app.logger.error("Banner upload failed: R2 configuration incomplete.")
            flash("Banner image storage is not fully configured.", "error")
            return redirect(url_for("admin_dashboard"))

        # -----------------------------------------
        # UPLOAD IMAGE TO CLOUDFLARE R2
        # -----------------------------------------

        image_file.seek(0)

        image_key = (
            f"motteck/banners/{uuid.uuid4().hex}.{extension}"
        )

        content_type = (
            image_file.mimetype or "image/jpeg"
        )

        r2_client.upload_fileobj(
            image_file,
            R2_BUCKET_NAME,
            image_key,
            ExtraArgs={"ContentType": content_type}
        )

        image_url = f"{public_base_url}/{image_key}"

        # -----------------------------------------
        # SAVE BANNER DETAILS TO SUPABASE
        # -----------------------------------------

        banner_data = {
            "business_name": business_name,
            "business_category": business_category,
            "title": title,
            "description": description,
            "image_url": image_url,
            "image_id": image_key,
            "placements": placements,
            "button_text": button_text,
            "business_phone": business_phone or None,
            "destination_url": destination_url or None,
            "whatsapp_number": whatsapp_number or None,
            "start_date": start_date,
            "expiry_date": expiry_date,
            "status": status
        }

        response = (
            supabase
            .table("banner_ads")
            .insert(banner_data)
            .execute()
        )

        if not response.data:
            app.logger.error(
                "Banner Supabase insert returned no rows."
            )

            flash(
                "Banner image uploaded, but banner details could not be saved.",
                "error"
            )
            return redirect(url_for("admin_dashboard"))

        app.logger.info(
            "BANNER CREATED: id=%s image=%s",
            response.data[0].get("id"),
            image_key
        )

        flash(
            "Banner advertisement created successfully!",
            "success"
        )

        return redirect(url_for("admin_dashboard"))

    except Exception:
        app.logger.exception("CREATE BANNER ERROR")

        flash(
            "Unable to create banner advertisement. Please check the server logs.",
            "error"
        )

        return redirect(url_for("admin_dashboard"))

# =========================================================
# GET ACTIVE BANNERS FOR WEBSITE
# =========================================================

@app.route("/get_banners/<placement>", methods=["GET"])
def get_banners(placement):

    try:
        placement = placement.strip().lower()

        if placement == "accessories":
            placement = "accessorie"

        allowed_placements = [
            "homepage",
            "car",
            "motobike",
            "truck",
            "spare_part",
            "accessorie"
        ]

        if placement not in allowed_placements:
            return jsonify({
                "success": False,
                "banners": []
            }), 400

        today = datetime.now(timezone.utc).date().isoformat()

        response = (
            supabase.table("banner_ads")
            .select(
                "id, business_name, title, description, "
                "image_url, placements, button_text, "
                "destination_url, business_phone, "
                "whatsapp_number, start_date, expiry_date"
            )
            .eq("status", "active")
            .lte("start_date", today)
            .gte("expiry_date", today)
            .execute()
        )

        all_banners = response.data or []

        active_banners = []

        for banner in all_banners:

            banner_placements = banner.get("placements") or []

            # Support JSON arrays and comma-separated values.
            if isinstance(banner_placements, str):
                try:
                    banner_placements = json.loads(banner_placements)
                except (json.JSONDecodeError, TypeError):
                    banner_placements = [
                        item.strip()
                        for item in banner_placements.split(",")
                    ]

            if not isinstance(banner_placements, list):
                continue

            normalized_placements = [
                str(item).strip().lower()
                for item in banner_placements
            ]

            if placement in normalized_placements:
                active_banners.append(banner)

        return jsonify({
            "success": True,
            "banners": active_banners
        })

    except Exception as e:

        app.logger.exception("GET BANNERS ERROR")

        return jsonify({
            "success": False,
            "banners": [],
            "error": str(e)
        }), 500

# =========================================================
# ADMIN - GET ALL BANNER CAMPAIGNS
# =========================================================

@app.route("/admin/banners", methods=["GET"])
def admin_get_banners():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:

        response = (
            supabase
            .table("banner_ads")
            .select("*")
            .order("created_at", desc=True)
            .execute()
        )

        banners = response.data or []

        return jsonify({
            "success": True,
            "banners": banners
        })

    except Exception as e:

        app.logger.exception("ADMIN GET BANNERS ERROR")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# =========================================================
# ADMIN - UPDATE OR DELETE BANNER CAMPAIGN
# =========================================================

@app.route(
    "/admin/banners/<banner_id>",
    methods=["PATCH", "DELETE"]
)
def manage_admin_banner(banner_id):

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:

        # =========================================
        # DELETE CAMPAIGN
        # =========================================

        if request.method == "DELETE":

            response = (
                supabase
                .table("banner_ads")
                .delete()
                .eq("id", banner_id)
                .execute()
            )

            if not response.data:
                return jsonify({
                    "success": False,
                    "error": "Banner campaign was not found or could not be deleted."
                }), 404

            return jsonify({
                "success": True,
                "message": "Banner campaign deleted successfully."
            })

        # =========================================
        # UPDATE CAMPAIGN
        # =========================================

        data = request.get_json(silent=True) or {}

        allowed_fields = {
            "business_name",
            "business_category",
            "title",
            "description",
            "button_text",
            "business_phone",
            "destination_url",
            "whatsapp_number",
            "start_date",
            "expiry_date",
            "status",
            "placements"
        }

        updates = {
            key: value
            for key, value in data.items()
            if key in allowed_fields
        }

        if not updates:
            return jsonify({
                "success": False,
                "error": "No valid campaign changes were provided."
            }), 400

        # Validate campaign status.
        if "status" in updates:
            if updates["status"] not in ["draft", "active"]:
                return jsonify({
                    "success": False,
                    "error": "Invalid campaign status."
                }), 400

        # Validate placements.
        if "placements" in updates:

            placements = updates["placements"]

            if not isinstance(placements, list) or not placements:
                return jsonify({
                    "success": False,
                    "error": "Select at least one banner placement."
                }), 400

            placements = [
                "accessorie" if str(value).lower() == "accessories"
                else str(value).strip().lower()
                for value in placements
            ]

            if any(value not in BANNER_PLACEMENTS for value in placements):
                return jsonify({
                    "success": False,
                    "error": "One or more banner placements are invalid."
                }), 400

            updates["placements"] = list(dict.fromkeys(placements))

        # Validate dates using supplied values or existing values.
        if "start_date" in updates or "expiry_date" in updates:

            existing = (
                supabase
                .table("banner_ads")
                .select("start_date,expiry_date")
                .eq("id", banner_id)
                .limit(1)
                .execute()
                .data
                or []
            )

            if not existing:
                return jsonify({
                    "success": False,
                    "error": "Banner campaign not found."
                }), 404

            start_value = updates.get(
                "start_date",
                existing[0].get("start_date")
            )

            expiry_value = updates.get(
                "expiry_date",
                existing[0].get("expiry_date")
            )

            try:
                start = date.fromisoformat(start_value)
                expiry = date.fromisoformat(expiry_value)
            except (ValueError, TypeError):
                return jsonify({
                    "success": False,
                    "error": "Please provide valid campaign dates."
                }), 400

            if expiry < start:
                return jsonify({
                    "success": False,
                    "error": "Expiry date cannot be earlier than start date."
                }), 400

        # Validate destination URL.
        if updates.get("destination_url"):
            if not updates["destination_url"].startswith(
                ("http://", "https://")
            ):
                return jsonify({
                    "success": False,
                    "error": "Enter a valid destination URL."
                }), 400

        response = (
            supabase
            .table("banner_ads")
            .update(updates)
            .eq("id", banner_id)
            .execute()
        )

        if not response.data:
            return jsonify({
                "success": False,
                "error": "Banner campaign could not be updated."
            }), 404

        return jsonify({
            "success": True,
            "message": "Banner campaign updated successfully.",
            "banner": response.data[0]
        })

    except Exception as e:

        app.logger.exception("MANAGE BANNER ERROR")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500



# ================= SUBMIT POST =================

@app.route("/submit-post", methods=["GET", "POST"])
def submit_post():

    # ================= LOGIN CHECK =================

    if not session.get("user_logged_in") or not session.get("user_id"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session["user_id"]
    account_type = session.get("account_type", "").strip().lower()

    # ================= CATEGORY CONFIGURATION =================

    ALL_POSTING_CATEGORIES = {
        "car": "Cars",
        "motobike": "Motorbikes / Bikes",
        "truck": "Trucks / Bus",
        "spare_part": "Spare Parts",
        "accessorie": "Accessories"
    }

    CATEGORY_ALIASES = {
        "car": "car",
        "motobike": "motobike",
        "truck": "truck",
        "spare_part": "spare_part",
        "spare_parts": "spare_part",
        "accessorie": "accessorie",
        "accessory": "accessorie",
        "accessories": "accessorie"
    }

    # ================= LOAD USER PROFILE =================

    try:
        profile_response = (
            supabase.table("profiles")
            .select("*")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )

        profile_rows = profile_response.data or []

        if not profile_rows:
            flash("Your account profile could not be found.", "error")
            return redirect(url_for("profile"))

        user_profile = profile_rows[0]

        # ================= SELLER INFORMATION =================

        submitter_name = (
            user_profile.get("full_name") or "Unknown"
        )
        
        if account_type == "business":
            submitter_phone = (
                user_profile.get("business_phone") or ""
            ).strip()
        else:
            submitter_phone = (
                user_profile.get("phone") or ""
            ).strip()


        submitter_email = (
            session.get("email")
            or user_profile.get("email")
            or ""
        )

        business_name = (
            user_profile.get("business_name")
            if account_type == "business"
            else None
        )

        submitter_location = (
            user_profile.get("business_town") or ""
        )

        submitter_town = (
            user_profile.get("business_town") or ""
        )

        # ================= POSTING PERMISSIONS =================

        saved_categories = user_profile.get("allowed_categories") or []

        if account_type == "business":

            allowed_categories = list(dict.fromkeys(
                CATEGORY_ALIASES.get(str(value).strip().lower())
                for value in saved_categories
                if CATEGORY_ALIASES.get(str(value).strip().lower())
            ))

        elif account_type == "individual":

            allowed_categories = [
                "car",
                "motobike",
                "truck"
            ]

        else:
            flash("Unable to determine your account type.", "error")
            return redirect(url_for("profile"))

    except Exception:

        app.logger.exception(
            "SUBMIT POST PROFILE LOAD ERROR"
        )

        flash(
            "We couldn't load your posting permissions. Please try again.",
            "error"
        )

        return redirect(url_for("profile"))

    posting_categories = [
        {
            "value": value,
            "label": ALL_POSTING_CATEGORIES[value]
        }
        for value in allowed_categories
        if value in ALL_POSTING_CATEGORIES
    ]

    # ================= PRICING =================

    INDIVIDUAL_LISTING_PRICES = {
        "7_days": 250,
        "1_month": 1200
    }

    PROMOTION_PRICES = {
        "sponsored": {
            "7_days": 100,
            "1_month": 3000
        },
        "featured": {
            "7_days": 1200,
            "1_month": 3200
        }
    }

    FREE_LISTING_CATEGORIES = {
        "spare_part",
        "accessorie"
    }

    # ================= DISPLAY SUBMISSION FORM =================

    if request.method == "GET":

        return render_template(
            "submit_post.html",
            account_type=account_type,
            allowed_categories=allowed_categories,
            posting_categories=posting_categories
        )

    # ================= COMMON FIELDS =================

    title = request.form.get("title", "").strip()

    submitted_category = request.form.get(
        "category", ""
    ).strip()

    category_key = (
        submitted_category.lower()
        .replace("-", "_")
        .replace(" ", "_")
    )

    category = CATEGORY_ALIASES.get(category_key, "")

    description = request.form.get(
        "description", ""
    ).strip()

    if not title or not category or not description:

        flash(
            "Please complete the title, category and description.",
            "error"
        )

        return redirect(url_for("submit_post"))

    # ================= CATEGORY VALIDATION =================

    if category not in ALL_POSTING_CATEGORIES:

        flash(
            "Please select a valid posting category.",
            "error"
        )

        return redirect(url_for("submit_post"))

    # ================= CATEGORY PERMISSION CHECK =================

    if category not in allowed_categories:

        if account_type == "individual":

            flash(
                "Individual accounts can only submit Cars, Motorbikes and Trucks.",
                "error"
            )

        else:

            flash(
                "Your business account is not approved to post in this category. "
                "Please contact MOTTECK if you need additional categories.",
                "error"
            )

        return redirect(url_for("submit_post"))

    # ================= PRICE =================

    price_raw = (
        request.form.get("price")
        or request.form.get("product_price")
        or ""
    ).strip().replace(",", "").replace("KSh", "").strip()

    price = None

    if price_raw:

        try:
            price = float(price_raw)

            if price < 0:
                raise ValueError("Negative price")

        except (ValueError, TypeError):

            flash(
                "Please enter a valid price.",
                "error"
            )

            return redirect(url_for("submit_post"))

    # ================= VEHICLE DETAILS =================

    vehicle_type = (
        request.form.get("vehicle_type")
        or request.form.get("car_type")
        or request.form.get("bike_type")
        or request.form.get("truck_type")
        or ""
    ).strip()

    year_raw = request.form.get(
        "vehicle_year", ""
    ).strip()

    mileage_raw = request.form.get(
        "mileage", ""
    ).strip()

    condition = (
        request.form.get("condition")
        or request.form.get("vehicle_condition")
        or ""
    ).strip()

    year = None
    mileage = None

    if year_raw:

        try:
            year = int(year_raw)

            if year < 1886 or year > datetime.utcnow().year + 2:
                raise ValueError("Invalid year")

        except (ValueError, TypeError):

            flash(
                "Please enter a valid vehicle year.",
                "error"
            )

            return redirect(url_for("submit_post"))

    if mileage_raw:

        try:
            mileage = int(
                mileage_raw.lower()
                .replace("km", "")
                .replace(",", "")
                .strip()
            )

            if mileage < 0:
                raise ValueError("Negative mileage")

        except (ValueError, TypeError):

            flash(
                "Please enter a valid mileage.",
                "error"
            )

            return redirect(url_for("submit_post"))

    # ================= PRODUCT DETAILS =================

    product_name = (
        request.form.get("product_name")
        or request.form.get("part_name")
        or ""
    ).strip()

    brand = request.form.get(
        "brand", ""
    ).strip()

    part_number = request.form.get(
        "part_number", ""
    ).strip()

    compatibility = (
        request.form.get("compatibility")
        or request.form.get("fits")
        or ""
    ).strip()

    location = (
        request.form.get("location")
        or request.form.get("town")
        or ""
    ).strip()

    # ================= OPTIONAL FIELDS =================

    fuel = request.form.get("fuel", "").strip()

    transmission = request.form.get(
        "transmission", ""
    ).strip()

    accessory_type = request.form.get(
        "accessory_type", ""
    ).strip()

    accessory_brand = request.form.get(
        "accessory_brand", ""
    ).strip()

    compatible_vehicle = request.form.get(
        "compatible_vehicle", ""
    ).strip()

    accessory_condition = request.form.get(
        "accessory_condition", ""
    ).strip()

    part_name = request.form.get(
        "part_name", ""
    ).strip()

    part_type = request.form.get(
        "part_type", ""
    ).strip()

    part_make = request.form.get(
        "part_make", ""
    ).strip()

    compatible_model = request.form.get(
        "compatible_model", ""
    ).strip()

    part_year = request.form.get(
        "part_year", ""
    ).strip()

    part_condition = request.form.get(
        "part_condition", ""
    ).strip()

    # ================= ACCOUNT / POST RULES =================

    requested_type = (
        request.form.get("post_type", "")
        .strip()
        .lower()
    )

    post_type = ""
    sale_method = None
    listing_duration = None
    commission_agreed = False
    promotion_duration = None
    promotion_price = None

    normalized_category = category

    is_free_listing_category = (
        normalized_category in FREE_LISTING_CATEGORIES
    )

    # ================= INDIVIDUAL =================

    if account_type == "individual":

        # Individuals can only submit For Sale listings.

        post_type = "for_sale"

        listing_duration = (
            request.form.get("listing_duration", "")
            .strip()
            .lower()
        )

        # Support older HTML value.

        if listing_duration == "1_week":
            listing_duration = "7_days"

        if listing_duration not in INDIVIDUAL_LISTING_PRICES:

            flash(
                "Please choose a valid listing duration.",
                "error"
            )

            return redirect(url_for("submit_post"))

        # Server-side listing fee calculation.

        promotion_price = INDIVIDUAL_LISTING_PRICES[
            listing_duration
        ]

        sale_method = None
        commission_agreed = False

    # ================= BUSINESS =================

    elif account_type == "business":

        post_type = requested_type or "normal"

        if post_type not in (
            "normal",
            "sponsored",
            "featured"
        ):

            flash(
                "Invalid business post type.",
                "error"
            )

            return redirect(url_for("submit_post"))

        sale_method = None
        listing_duration = None
        commission_agreed = False

        # Normal business listings.

        if post_type == "normal":

            promotion_duration = None
            promotion_price = None

            if not is_free_listing_category:
                listing_duration = (
                    request.form.get("promotion_duration", "")
                    .strip()
                    .lower()
                )

                business_listing_prices = {
                    "7_days": 60,
                    "1_month": 1500
                }

                if listing_duration not in business_listing_prices:
                    flash(
                        "Please choose a valid listing duration.",
                        "error"
                    )
                    return redirect(url_for("submit_post"))

                promotion_price = business_listing_prices[
                    listing_duration
                ]    

        # Sponsored and Featured business listings.

        elif post_type in ("sponsored", "featured"):

            promotion_duration = (
                request.form.get("promotion_duration", "")
                .strip()
                .lower()
            )

            valid_durations = PROMOTION_PRICES[post_type]

            if promotion_duration not in valid_durations:

                flash(
                    "Please choose a valid promotion duration.",
                    "error"
                )

                return redirect(url_for("submit_post"))

            # Calculate price on the server.

            promotion_price = valid_durations[
                promotion_duration
            ]

    # ================= COLLECT IMAGES =================

    image_files = [
        image
        for image in request.files.getlist("images")
        if image and image.filename
    ]

    max_images = (
        10 if account_type == "individual" else 10
    )

    if len(image_files) > max_images:

        flash(
            f"You can upload a maximum of {max_images} photos.",
            "error"
        )

        return redirect(url_for("submit_post"))

    # ================= CLOUDFLARE R2 UPLOAD =================

    image_urls = []

    r2_public_base_url = os.environ.get(
        "R2_PUBLIC_BASE_URL", ""
    ).rstrip("/")

    if image_files and not r2_public_base_url:

        app.logger.error(
            "R2_PUBLIC_BASE_URL is missing from Render environment variables."
        )

        flash(
            "Image storage is not configured. Please try again later.",
            "error"
        )

        return redirect(url_for("submit_post"))

    try:

        allowed_extensions = {
            ".jpg",
            ".jpeg",
            ".png",
            ".webp"
        }

        for image_file in image_files:

            filename = image_file.filename or ""

            extension = os.path.splitext(filename)[1].lower()

            if extension not in allowed_extensions:

                raise ValueError(
                    f"Unsupported image extension: {extension}"
                )

            image_key = (
                f"motteck/submissions/{uuid.uuid4().hex}{extension}"
            )

            content_type = (
                image_file.mimetype or "image/jpeg"
            )

            image_file.seek(0)

            r2_client.upload_fileobj(
                image_file,
                R2_BUCKET_NAME,
                image_key,
                ExtraArgs={
                    "ContentType": content_type
                }
            )

            image_url = (
                f"{r2_public_base_url}/{image_key}"
            )

            image_urls.append(image_url)

    except Exception:

        app.logger.exception(
            "CLOUDFLARE R2 SUBMISSION IMAGE UPLOAD ERROR"
        )

        flash(
            "We couldn't upload your images. Please try again.",
            "error"
        )

        return redirect(url_for("submit_post"))

    # ================= SUBMISSION DATA =================

    submission_data = {

        "user_id": user_id,

        # Seller information

        "account_type": account_type,
        "submitter_account_type": account_type,
        "submitter_name": submitter_name,
        "submitter_phone": submitter_phone,
        "submitter_email": submitter_email,
        "business_name": business_name,
        "submitter_location": submitter_location,
        "town": submitter_town,

        # Listing information

        "title": title,
        "category": category,
        "description": description,
        "image_urls": image_urls,

        # Post rules

        "post_type": post_type,
        "sale_method": sale_method,
        "listing_duration": listing_duration,
        "commission_agreed": commission_agreed,

        # Promotion information

        "promotion_duration": promotion_duration,
        "promotion_price": promotion_price,

        # Approval status

        "status": "pending"
    }

    # ================= OPTIONAL DATABASE FIELDS =================

    optional_fields = {

        "price": price,

        "vehicle_type": vehicle_type or None,
        "vehicle_year": year,
        "mileage": mileage,
        "fuel": fuel or None,
        "transmission": transmission or None,
        "condition": condition or None,

        "product_name": product_name or None,
        "brand": brand or None,
        "part_number": part_number or None,
        "compatibility": compatibility or None,
        "location": location or None,

        "accessory_type": accessory_type or None,
        "accessory_brand": accessory_brand or None,
        "compatible_vehicle": compatible_vehicle or None,
        "accessory_condition": accessory_condition or None,

        "part_name": part_name or None,
        "part_type": part_type or None,
        "part_make": part_make or None,
        "compatible_model": compatible_model or None,
        "part_year": part_year or None,
        "part_condition": part_condition or None
    }

    submission_data.update(optional_fields)

    # ================= SAVE TO SUPABASE =================

    try:

        response = (
            supabase.table("post_submissions")
            .insert(submission_data)
            .execute()
        )

        if not response.data:

            flash(
                "Your submission could not be saved. Please try again.",
                "error"
            )

            return redirect(url_for("submit_post"))

        # ================= SUCCESS MESSAGES =================

        if account_type == "individual":

            flash(
                f"Your For Sale submission has been sent for approval. "
                f"Listing fee: KSh {promotion_price:,}. "
                f"Payment is Coming Soon.",
                "success"
            )

        elif account_type == "business" and post_type in (
            "sponsored",
            "featured"
        ):

            flash(
                f"Your {post_type} submission is awaiting review. "
                f"Promotion price: KSh {promotion_price:,}. "
                f"Payment is Coming Soon.",
                "success"
            )

        elif account_type == "business" and post_type == "normal":

            if is_free_listing_category:

                flash(
                    "Your accessory or spare part listing has been "
                    "submitted for admin approval. Normal listings "
                    "in this category are free.",
                    "success"
                )

            else:

                flash(
                    "Your business listing has been sent for admin approval.",
                    "success"
                )

        return redirect(url_for("my_submissions"))

    except Exception:

        app.logger.exception(
            "POST SUBMISSION DATABASE ERROR"
        )

        flash(
            "Your submission could not be saved. "
            "Check the server logs for the database error.",
            "error"
        )

        return redirect(url_for("submit_post"))

# ================= MY SUBMISSIONS =================

@app.route("/my-submissions")
def my_submissions():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    try:

        response = (
            supabase.table("post_submissions")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )

        submissions = response.data or []

        # Get published posts belonging to this seller.
        posts_response = (
            supabase.table("posts")
            .select(
                "id,submission_id,listing_expires_at,"
                "category,post_type,is_sponsored,is_featured"
            )
            .eq("user_id", user_id)
            .execute()
        )

        posts_by_submission = {
            str(post["submission_id"]): post
            for post in (posts_response.data or [])
            if post.get("submission_id") is not None
        }

        now = datetime.now(timezone.utc)

        for submission in submissions:

            submission["display_status"] = (
                submission.get("status") or "pending"
            )

            submission["expiry_display"] = None
            submission["can_renew"] = False

            post = posts_by_submission.get(
                str(submission["id"])
            )

            if not post or submission.get("status") != "approved":
                continue

            category = (
                post.get("category") or ""
            ).strip().lower()

            post_type = (
                post.get("post_type") or "normal"
            ).strip().lower()

            is_normal_vehicle = (
                category in {
                    "car", "truck", "motobike", "motorbike"
                }
                and post_type == "normal"
                and not post.get("is_sponsored")
                and not post.get("is_featured")
            )

            if not is_normal_vehicle:
                continue

            expiry = post.get("listing_expires_at")

            if not expiry:
                continue

            try:

                expiry_dt = datetime.fromisoformat(
                    expiry.replace("Z", "+00:00")
                )

                if expiry_dt.tzinfo is None:
                    expiry_dt = expiry_dt.replace(
                        tzinfo=timezone.utc
                    )

                submission["expiry_display"] = (
                    expiry_dt.astimezone(
                        timezone(timedelta(hours=3))
                    ).strftime("%d %b %Y")
                )

                if expiry_dt > now:
                    submission["display_status"] = "active"
                else:
                    submission["display_status"] = "expired"
                    submission["can_renew"] = True

            except (ValueError, TypeError, AttributeError):
                print(
                    "INVALID DASHBOARD EXPIRY:",
                    post.get("id"),
                    expiry
                )

        return render_template(
            "my_submissions.html",
            submissions=submissions,
            account_type=session.get("account_type")
        )

    except Exception as e:

        print("MY SUBMISSIONS ERROR:", repr(e))

        flash(
            "We couldn't load your submissions. Please try again.",
            "error"
        )

        return redirect(url_for("profile"))


# ================= SPONSORED POSTS PAGE =================

@app.route("/sponsored-posts")
def sponsored_posts():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    try:

        response = (
            supabase
            .table("posts")
            .select("*")
            .eq("user_id", user_id)
            .eq("is_sponsored", True)
            .order("created_at", desc=True)
            .execute()
        )

        posts = response.data or []

        # ================= TOTALS =================

        total_ad_views = sum(
            int(post.get("ad_views") or 0)
            for post in posts
        )

        total_ad_clicks = sum(
            int(post.get("ad_clicks") or 0)
            for post in posts
        )

        total_likes = sum(
            int(post.get("likes") or 0)
            for post in posts
        )

        # Current time for Active / Expired status
        now = datetime.utcnow().isoformat()

        return render_template(
            "sponsored_posts.html",
            posts=posts,
            total_ad_views=total_ad_views,
            total_ad_clicks=total_ad_clicks,
            total_likes=total_likes,
            now=now
        )

    except Exception as e:

        print("SPONSORED POSTS PAGE ERROR:", repr(e))

        flash(
            "We couldn't load your sponsored posts right now.",
            "error"
        )

        return redirect(url_for("profile"))


# ================= FEATURED POSTS PAGE =================

@app.route("/featured-posts")
def featured_posts():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    try:

        response = (
            supabase
            .table("posts")
            .select("*")
            .eq("user_id", user_id)
            .eq("is_featured", True)
            .order("created_at", desc=True)
            .execute()
        )

        posts = response.data or []

        # ================= TOTALS =================

        total_views = sum(
            int(post.get("views") or 0)
            for post in posts
        )

        total_likes = sum(
            int(post.get("likes") or 0)
            for post in posts
        )

        return render_template(
            "featured_posts.html",
            posts=posts,
            total_views=total_views,
            total_likes=total_likes,
        )

    except Exception as e:

        print("FEATURED POSTS PAGE ERROR:", repr(e))

        flash(
            "We couldn't load your featured posts right now.",
            "error"
        )

        return redirect(url_for("profile"))



# =========================================================
# DASHBOARD
# =========================================================

@app.route("/dashboard")
def dashboard():

    if not session.get("user_id"):
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")
    account_type = session.get("account_type", "individual")

    try:

        # =========================================
        # GET USER POSTS
        # =========================================

        posts_response = (
            supabase
            .table("posts")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )

        posts = posts_response.data or []

        total_views = sum(
            int(post.get("views") or 0)
            for post in posts
        )

        # =========================================
        # CHECK BUSINESS ORDER ELIGIBILITY
        # =========================================

        order_categories = {
            "spare_part",
            "spare parts",
            "sparepart",
            "spareparts",
            "accessorie",
            "accessory",
            "accessories"
        }

        can_receive_orders = False

        if account_type == "business":

            for post in posts:

                category = str(
                    post.get("category") or ""
                ).strip().lower()

                if category in order_categories:

                    can_receive_orders = True
                    break

        # =========================================
        # GET CHECKOUT ORDERS
        # =========================================

        orders = []

        if account_type == "business" and can_receive_orders:

            # Only orders belonging to this business
            orders_response = (
                supabase
                .table("orders")
                .select("*")
                .eq("seller_id", user_id)
                .order("created_at", desc=True)
                .execute()
            )

            all_business_orders = orders_response.data or []

            # Only spare parts and accessory orders
            orders = [
                order
                for order in all_business_orders
                if str(
                    order.get("product_type") or ""
                ).strip().lower() in order_categories
            ]

        elif account_type != "business":

            # Individuals see orders they personally placed
            orders_response = (
                supabase
                .table("orders")
                .select("*")
                .eq("customer_id", user_id)
                .order("created_at", desc=True)
                .execute()
            )

            orders = orders_response.data or []

        total_orders = len(orders)

        # =========================================
        # BUSINESS ORDER COUNTS PER POST
        # =========================================

        if account_type == "business":

            orders_by_post = {}

            for order in orders:

                post_id = order.get("post_id")

                if post_id is not None:

                    post_id = str(post_id)

                    orders_by_post[post_id] = (
                        orders_by_post.get(post_id, 0) + 1
                    )

            for post in posts:

                post["orders_count"] = orders_by_post.get(
                    str(post.get("id")),
                    0
                )

        # =========================================
        # EXISTING POST STATISTICS
        # =========================================

        total_likes = sum(
            int(post.get("likes") or 0)
            for post in posts
        )

        total_comments = sum(
            int(post.get("comments_count") or 0)
            for post in posts
        )

        # =========================================
        # TEMPORARY VALUES
        # =========================================

        total_saves = 0
        saved_posts = []

        total_followers_gained = 0
        total_interactions = total_comments

        # =========================================
        # DISPLAY DASHBOARD
        # =========================================

        return render_template(
            "dashboard.html",

            posts=posts,

            orders=orders,
            total_orders=total_orders,

            saved_posts=saved_posts,
            total_saves=total_saves,

            can_receive_orders=can_receive_orders,

            total_views=total_views,

            total_likes=total_likes,
            total_comments=total_comments,

            total_followers_gained=total_followers_gained,
            total_interactions=total_interactions,

            account_type=account_type
        )

    except Exception as e:

        print("DASHBOARD ERROR:", repr(e))

        return render_template(
            "dashboard.html",

            posts=[],
            orders=[],
            total_orders=0,

            saved_posts=[],
            total_saves=0,

            can_receive_orders=False,

            total_views=0,
            total_likes=0,
            total_comments=0,

            total_followers_gained=0,
            total_interactions=0,

            account_type=account_type
        )




# ============= DELETE POST FROM DASHBOARD ============

@app.route("/delete-post/<post_id>", methods=["POST"])
def delete_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login_user"))

    user_id = session["user_id"]

    try:

        # Delete ONLY the user's own post
        supabase.table("posts") \
            .delete() \
            .eq("id", post_id) \
            .eq("user_id", user_id) \
            .execute()

        return redirect(url_for("dashboard"))

    except Exception as e:

        print("Delete post error:", repr(e))

        return redirect(url_for("dashboard"))
           

# =========================================================
# BUSINESS ORDER DECISION
# =========================================================

@app.route(
    "/business/order/<int:order_id>/decision",
    methods=["POST"]
)
def business_order_decision(order_id):

    # =========================================
    # LOGIN AND BUSINESS CHECK
    # =========================================

    if not session.get("user_logged_in"):

        flash("Please log in first.", "error")

        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    account_type = session.get("account_type", "individual")

    if not user_id or account_type != "business":

        flash(
            "Only business accounts can manage customer orders.",
            "error"
        )

        return redirect(url_for("dashboard"))

    # =========================================
    # GET DECISION
    # =========================================

    decision = (
        request.form.get("decision") or ""
    ).strip().lower()

    if decision == "available":

        new_status = "in_progress"

    elif decision == "unavailable":

        new_status = "unavailable"

    else:

        flash("Invalid order decision.", "error")

        return redirect(url_for("dashboard"))

    try:

        # =========================================
        # UPDATE ONLY THIS BUSINESS'S NEW ORDER
        # =========================================

        response = (
            supabase
            .table("orders")
            .update({
                "order_status": new_status
            })
            .eq("id", order_id)
            .eq("seller_id", user_id)
            .eq("order_status", "new")
            .execute()
        )

        if not response.data:

            flash(
                "Order could not be updated. It may already have been processed.",
                "error"
            )

            return redirect(url_for("dashboard"))

        if decision == "available":

            flash(
                "Order accepted. You can now proceed with fulfilment.",
                "success"
            )

        else:

            flash(
                "Order marked as unavailable.",
                "success"
            )

    except Exception as e:

        print("BUSINESS ORDER DECISION ERROR:", repr(e))

        flash(
            "Unable to update this order. Please try again.",
            "error"
        )

    return redirect(url_for("dashboard"))

    
 # =========================================================
# ENRICH POSTS WITH AUTHOR PROFILE INFORMATION
# =========================================================

def enrich_posts_with_profiles(posts, viewer_id=None):
    """
    Adds public author information to every post.

    Uses:
        posts.user_id
            ↓
        profiles.id

    Adds:
        full_name
        business_name
        account_type
        profile_image
        is_following
        viewer_is_author
        time_ago
    """

    if not posts:
        return posts

    # ---------------------------------------
    # GET AUTHOR IDS
    # ---------------------------------------

    author_ids = list({
        str(post["user_id"])
        for post in posts
        if post.get("user_id")
    })

    # ---------------------------------------
    # GET AUTHOR PROFILES
    # ---------------------------------------

    profiles_map = {}

    if author_ids:
        profile_response = (
            supabase
            .table("profiles")
            .select(
                "id,full_name,account_type,"
                "profile_image,business_name,bio,is_verified,"
                "phone,business_phone"
            )
            .in_("id", author_ids)
            .execute()
        )

        for profile in profile_response.data or []:
            profiles_map[str(profile["id"])] = profile

    # ---------------------------------------
    # GET WHO VIEWER IS FOLLOWING
    # ---------------------------------------

    following_ids = set()

    if viewer_id and author_ids:

        follow_response = (
            supabase
            .table("follows")
            .select("following_id")
            .eq("follower_id", viewer_id)
            .in_("following_id", author_ids)
            .execute()
        )

        following_ids = {
            str(row["following_id"])
            for row in (follow_response.data or [])
        }

    # ---------------------------------------
    # ENRICH EACH POST
    # ---------------------------------------

    for post in posts:

        author_id = (
            str(post["user_id"])
            if post.get("user_id")
            else None
        )

        profile = profiles_map.get(author_id, {})

        post["full_name"] = profile.get("full_name")
        post["business_name"] = profile.get("business_name")
        post["account_type"] = profile.get("account_type")
        post["profile_image"] = profile.get("profile_image")

        # Seller contact information
        seller_account_type = str(
            profile.get("account_type") or ""
        ).strip().lower()

        if seller_account_type == "business":
            post["phone"] = (
                profile.get("business_phone") or ""
            ).strip()
        else:
            post["phone"] = (
                profile.get("phone") or ""
            ).strip()
        
        # Optional public profile information
        post["bio"] = profile.get("bio")
        post["is_verified"] = profile.get("is_verified", False)

        # Follow information
        post["is_following"] = (
            author_id in following_ids
            if author_id
            else False
        )

        post["viewer_is_author"] = (
            viewer_id is not None
            and author_id == viewer_id
        )

        post["time_ago"] = time_ago(
            post.get("created_at", "")
        )

    return posts  

def is_public_listing_active(post, now):
    category = (post.get("category") or "").strip().lower()
    post_type = (post.get("post_type") or "normal").lower()

    # Only apply listing expiry to normal vehicle posts.
    if (
        post_type != "normal"
        or post.get("is_sponsored")
        or post.get("is_featured")
        or category not in {"car", "motobike", "motorbike", "truck"}
    ):
        return True

    expiry = post.get("listing_expires_at")

    # Keep older listings without an expiry visible for now.
    if not expiry:
        return True

    try:
        expiry_date = datetime.fromisoformat(
            expiry.replace("Z", "+00:00")
        )

        if expiry_date.tzinfo is None:
            expiry_date = expiry_date.replace(tzinfo=timezone.utc)

        return expiry_date > now

    except (ValueError, TypeError, AttributeError):
        print("INVALID LISTING EXPIRY:", post.get("id"), expiry)
        return False
    
# ==  =======================================================
# GET POSTS
# =========================================================

@app.route("/get_posts")
def get_posts():

    try:

        posts = (
            supabase
            .table("posts")
            .select("*")
            .execute()
            .data
            or []
        )

        # Current logged-in user
        viewer_id = None

        if (
            session.get("user_logged_in")
            and session.get("user_id")
        ):
            viewer_id = str(session["user_id"])

        # Hide expired normal vehicle listings from public feeds.
        now = datetime.now(timezone.utc)

        posts = [
            post for post in posts
            if is_public_listing_active(post, now)
        ]

        # Add author/profile information
        posts = enrich_posts_with_profiles(
            posts,
            viewer_id
        )

        # Newest first
        posts.sort(
            key=lambda x: x.get("created_at", ""),
            reverse=True
        )

        return jsonify(posts)

    except Exception as e:

        print(
            "GET POSTS ERROR:",
            repr(e)
        )

        return jsonify({
            "error": str(e)
        }), 500

# =========================================================
# ADMIN - LOAD ALL PUBLISHED POSTS
# =========================================================

@app.route("/admin/posts")
def admin_published_posts():

    # Only allow admin access
    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:

        posts = (
            supabase
            .table("posts")
            .select("*")
            .execute()
            .data
            or []
        )

        # Add author/profile information
        posts = enrich_posts_with_profiles(
            posts,
            None
        )

        # Newest posts first
        posts.sort(
            key=lambda x: x.get("created_at", ""),
            reverse=True
        )

        return jsonify({
            "success": True,
            "posts": posts
        })

    except Exception as e:

        print(
            "ADMIN PUBLISHED POSTS ERROR:",
            repr(e)
        )

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# ================= GET SINGLE POST (EDIT) =================
@app.route("/get_post/<int:post_id>")
def get_post(post_id):

    if not session.get("logged_in"):
        return jsonify({"error": "unauthorized"}), 403

    try:
        post = supabase.table("posts") \
            .select("*") \
            .eq("id", post_id) \
            .execute().data

        if not post:
            return jsonify({"error": "not found"}), 404

        return jsonify(post[0])

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# =========================================================
# ADMIN - UPDATE PUBLISHED POST
# =========================================================

@app.route("/admin/update-post/<int:post_id>", methods=["POST"])
def admin_update_published_post(post_id):

    import os
    import requests

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:

        # Confirm the post exists
        existing_response = (
            supabase.table("posts")
            .select("*")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not existing_response.data:
            return jsonify({
                "success": False,
                "error": "Post not found."
            }), 404

        existing_post = existing_response.data[0]

        # Checkbox values
        is_featured = request.form.get("is_featured") == "on"
        is_sponsored = request.form.get("is_sponsored") == "on"

        # Promotion expiry
        sponsored_until = existing_post.get("sponsored_until")

        if is_sponsored:
            duration = request.form.get("promotion_duration", "")

            duration_days = {
                "24_hours": 1,
                "3_days": 3,
                "1_week": 7,
                "1_month": 30
            }

            days = duration_days.get(duration, 30)

            sponsored_until = (
                datetime.utcnow() + timedelta(days=days)
            ).isoformat()

        else:
            sponsored_until = None

        # Keep post type and promotion flags consistent
        post_type = request.form.get("post_type", "normal").strip().lower()

        if post_type == "featured":
            is_featured = True
            is_sponsored = False
            sponsored_until = None

        elif post_type == "sponsored":
            is_sponsored = True
            is_featured = False

            if not sponsored_until:
                sponsored_until = (
                    datetime.utcnow() + timedelta(days=30)
                ).isoformat()

        else:
            is_featured = False
            is_sponsored = False
            sponsored_until = None

        # Build update data
        update_data = {
            "title": request.form.get("title", "").strip(),
            "category": request.form.get("category", "").strip(),
            "description": request.form.get("description", "").strip(),

            "post_type": post_type,
            "promotion_duration": request.form.get("promotion_duration") or None,

            "is_featured": is_featured,
            "is_sponsored": is_sponsored,
            "sponsored_until": sponsored_until,

            "vehicle_type": request.form.get("vehicle_type") or None,
            "year": request.form.get("year") or None,
            "mileage": request.form.get("mileage") or None,
            "condition": request.form.get("condition") or None,
            "transmission": request.form.get("transmission") or None,
            "price": request.form.get("price") or None,
            "account_type": request.form.get("account_type") or None
        }

        # Upload replacement image only if one was selected
        image_file = request.files.get("image")

        if image_file and image_file.filename:

            cloudflare_account_id = os.getenv(
                "CLOUDFLARE_ACCOUNT_ID"
            )

            cloudflare_api_token = os.getenv(
                "CLOUDFLARE_IMAGES_API_TOKEN"
            )

            delivery_url = os.getenv(
                "CLOUDFLARE_IMAGES_DELIVERY_URL"
            )

            if not all([
                cloudflare_account_id,
                cloudflare_api_token,
                delivery_url
            ]):
                return jsonify({
                    "success": False,
                    "error": "Cloudflare Images is not configured."
                }), 500

            upload_url = (
                "https://api.cloudflare.com/client/v4/accounts/"
                f"{cloudflare_account_id}/images/v1"
            )

            upload_response = requests.post(
                upload_url,
                headers={
                    "Authorization": f"Bearer {cloudflare_api_token}"
                },
                files={
                    "file": (
                        image_file.filename,
                        image_file.stream,
                        image_file.mimetype
                    )
                },
                timeout=60
            )

            upload_response.raise_for_status()
            upload_result = upload_response.json()

            if not upload_result.get("success"):
                return jsonify({
                    "success": False,
                    "error": "Replacement image upload failed."
                }), 500

            image_id = upload_result["result"]["id"]

            update_data["image_url"] = (
                f"{delivery_url.rstrip('/')}/{image_id}"
            )

        # Update Supabase
        update_response = (
            supabase.table("posts")
            .update(update_data)
            .eq("id", post_id)
            .execute()
        )

        if not update_response.data:
            return jsonify({
                "success": False,
                "error": "Post could not be updated."
            }), 500

        return jsonify({
            "success": True,
            "message": "Published post updated successfully."
        })

    except Exception as e:

        app.logger.exception("ADMIN UPDATE POST ERROR")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# =========================================================
# ADMIN - DELETE PUBLISHED POST
# =========================================================

@app.route("/admin/delete-post/<int:post_id>", methods=["POST"])
def admin_delete_published_post(post_id):

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    try:

        existing_response = (
            supabase.table("posts")
            .select("id")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not existing_response.data:
            return jsonify({
                "success": False,
                "error": "Post not found."
            }), 404

        supabase.table("posts") \
            .delete() \
            .eq("id", post_id) \
            .execute()

        return jsonify({
            "success": True,
            "message": "Post deleted successfully."
        })

    except Exception as e:

        app.logger.exception("ADMIN DELETE POST ERROR")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# ================= HOME POSTS =================

@app.route("/get_home_posts")
def get_home_posts():
    try:
        all_posts = (
            supabase
            .table("posts")
            .select("*")
            .execute()
            .data
            or []
        )

        viewer_id = None

        if session.get("user_logged_in") and session.get("user_id"):
            viewer_id = str(session["user_id"])

        now = datetime.now(timezone.utc)

        all_posts = [
            post for post in all_posts
            if is_public_listing_active(post, now)
        ]

        all_posts = enrich_posts_with_profiles(all_posts, viewer_id)

        # ==========================================
        # FEATURED POSTS - MANUAL PICKS, MAX 8
        # ==========================================
        featured = sorted(
            [p for p in all_posts if p.get("is_featured")],
            key=lambda p: p.get("created_at") or "",
            reverse=True
        )[:8]

        featured_ids = {str(p["id"]) for p in featured}

        # ==========================================
        # ACTIVE SPONSORED POSTS
        # ==========================================
        active_sponsored = []

        for post in all_posts:
            if not post.get("is_sponsored"):
                continue

            expiry = post.get("sponsored_until")

            if not expiry:
                active_sponsored.append(post)
                continue

            try:
                expiry_date = datetime.fromisoformat(
                    expiry.replace("Z", "+00:00")
                )

                # Compare timezone-aware dates safely.
                if expiry_date.tzinfo is None:
                    expiry_date = expiry_date.replace(
                        tzinfo=timezone.utc
                    )

                if expiry_date > datetime.now(timezone.utc):
                    active_sponsored.append(post)

            except (ValueError, TypeError, AttributeError):
                # Preserve the existing behavior for invalid expiry data.
                active_sponsored.append(post)

        active_sponsored.sort(
            key=sponsored_score,
            reverse=True
        )

        # Don't show a featured post a second time in the feed.
        sponsored = [
            p for p in active_sponsored
            if str(p["id"]) not in featured_ids
        ]

        sponsored_ids = {
            str(p["id"]) for p in active_sponsored
        }

        # ==========================================
        # ORGANIC POSTS - NEWEST FIRST
        # No trending filter; every eligible organic
        # post remains in the normal feed.
        # ==========================================
        recent = [
            p for p in all_posts
            if str(p["id"]) not in featured_ids
            and str(p["id"]) not in sponsored_ids
        ]

        recent.sort(
            key=lambda p: p.get("created_at") or "",
            reverse=True
        )


        return jsonify({
            "featured": featured,
            "recent": recent,
            "sponsored": sponsored,

            # Temporary compatibility with existing homepage JS.
            # We'll remove the old Trending section from the HTML/JS next.
            "trending": []
        })

    except Exception as e:
        print("HOME POSTS ERROR:", repr(e))

        return jsonify({
            "error": "Unable to load homepage posts",
            "featured": [],
            "recent": [],
            "sponsored": [],
            "trending": []
        }), 500


# =========================================================
# MOTTECK - UNIVERSAL HOMEPAGE SEARCH
# =========================================================

@app.route("/search_posts", methods=["GET"])
def search_posts():

    try:
        search_text = request.args.get("q", "").strip()

        if not search_text:
            return jsonify({
                "success": True,
                "posts": [],
                "total": 0
            })

        # =========================================
        # DETECT CATEGORY FROM SEARCH PHRASE
        # =========================================

        category_filter = None

        category_patterns = [
            (r"\b(spare[\s_-]*parts?)\b", "spare_part"),
            (r"\b(accessories|accessory)\b", "accessorie"),
            (r"\b(cars?|sedans?)\b", "car"),
            (r"\b(trucks?)\b", "truck"),
            (r"\b(motobikes?|motorcycles?|bikes?)\b", "motobike")
        ]

        for pattern, category in category_patterns:

            match = re.search(
                pattern,
                search_text,
                flags=re.IGNORECASE
            )

            if match:
                category_filter = category

                search_text = (
                    search_text[:match.start()] +
                    " " +
                    search_text[match.end():]
                ).strip()

                break

        # =========================================
        # CLEAN SEARCH TERMS
        # =========================================

        search_terms = list(dict.fromkeys(
            re.findall(r"[a-zA-Z0-9]+", search_text.lower())
        ))

        if not search_terms and not category_filter:
            return jsonify({
                "success": True,
                "posts": [],
                "total": 0
            })

        # =========================================
        # SEARCHABLE DATABASE COLUMNS
        # =========================================

        searchable_fields = [
            "title",
            "description",
            "category",
            "post_type",
            "location",
            "brand",
            "product_name",
            "accessory_type",
            "accessory_brand",
            "compatible_vehicle",
            "part_name",
            "part_type",
            "part_make",
            "compatible_model",
            "part_year",
            "part_number",
            "part_condition",
            "accessory_condition",
            "compatibility",
            "vehicle_type",
            "vehicle_year",
            "condition"
        ]

        # =========================================
        # BUILD DATABASE SEARCH
        # =========================================

        query = (
            supabase
            .table("posts")
            .select("*")
        )

        # Restrict results only when a category was specified.
        if category_filter:
            query = query.eq("category", category_filter)

        # Every search word must match at least one field.
        # Different words can match different fields.
        for term in search_terms:

            conditions = ",".join(
                f"{field}.ilike.%{term}%"
                for field in searchable_fields
            )

            query = query.or_(conditions)

        # Return newest matching published listings first.
        response = (
            query
            .order("created_at", desc=True)
            .limit(60)
            .execute()
        )

        posts = response.data or []

        return jsonify({
            "success": True,
            "posts": posts,
            "total": len(posts),
            "category": category_filter
        })

    except Exception as e:

        print("MOTTECK SEARCH ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to search MOTTECK listings.",
            "posts": [],
            "total": 0
        }), 500

# ---------------------------------------------------------
# CATEGORY ALIASES
# ---------------------------------------------------------

SEARCH_CATEGORY_ALIASES = {
    "car": ["car", "cars"],
    "truck": ["truck", "trucks"],
    "motobike": ["motobike", "motobike", "motobikes",
                 "motorcycle", "motorcycles", "bike", "bikes"],
    "spare_part": ["spare_part", "spare_parts",
                   "spare part", "spare parts"],
    "accessorie": ["accessorie", "accessories",
                   "accessory", "accessorie"]
}


def normalize_search_text(value):
    """Normalize values for consistent matching."""
    if value is None:
        return ""

    value = str(value).lower().strip()
    value = re.sub(r"[_-]+", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value


def normalize_search_category(category):
    category = normalize_search_text(category)

    for canonical, aliases in SEARCH_CATEGORY_ALIASES.items():
        if category in [
            normalize_search_text(alias) for alias in aliases
        ]:
            return canonical

    return None


# ---------------------------------------------------------
# FETCH ALL PUBLISHED POSTS
# Uses pagination to avoid Supabase's default row limit.
# ---------------------------------------------------------

def get_all_published_search_posts():

    all_posts = []
    page_size = 500
    start = 0

    while True:

        response = (
            supabase.table("posts")
            .select("*")
            .range(start, start + page_size - 1)
            .execute()
        )

        batch = response.data or []

        if not batch:
            break

        all_posts.extend(batch)

        if len(batch) < page_size:
            break

        start += page_size

    return all_posts


# ---------------------------------------------------------
# BUILD SEARCHABLE TEXT FROM A POST
# ---------------------------------------------------------

def get_post_search_text(post):

    fields = [
        "title",
        "description",
        "category",
        "post_type",
        "vehicle_type",
        "vehicle_year",
        "brand",
        "price",
        "location",
        "condition",
        "fuel",
        "transmission",
        "mileage",

        # Accessories
        "product_name",
        "accessory_type",
        "accessory_brand",
        "compatible_vehicle",
        "accessory_condition",

        # Spare parts
        "part_name",
        "part_type",
        "part_make",
        "compatible_model",
        "part_year",
        "part_number",
        "part_condition",

        # Other product details
        "compatibility"
    ]

    values = []

    for field in fields:
        value = post.get(field)

        if value is not None:
            values.append(str(value))

    return normalize_search_text(" ".join(values))


# ---------------------------------------------------------
# GET CATEGORY POSTS
# ---------------------------------------------------------

def filter_search_posts_by_category(posts, category=None):

    if not category or category == "all":
        return posts

    canonical = normalize_search_category(category)

    if not canonical:
        return []

    allowed = [
        normalize_search_text(value)
        for value in SEARCH_CATEGORY_ALIASES[canonical]
    ]

    return [
        post for post in posts
        if normalize_search_text(post.get("category")) in allowed
    ]


# ---------------------------------------------------------
# MATCH SEARCH QUERY
# ---------------------------------------------------------


def search_post_matches(post, query):

    query = normalize_search_text(query)

    if not query:
        return False

    category = normalize_search_category(
        post.get("category")
    )

    if category == "spare_part":

        fields = [
            "part_make",
            "compatible_model",
            "compatibility",
            "part_name",
            "part_type",
            "part_number",
            "title",
            "description"
        ]

        searchable = normalize_search_text(
            " ".join(
                str(post.get(field) or "")
                for field in fields
            )
        )

    elif category == "accessorie":

        fields = [
            "compatible_vehicle",
            "compatibility",
            "product_name",
            "accessory_type",
            "accessory_brand",
            "title",
            "description"
        ]

        searchable = normalize_search_text(
            " ".join(
                str(post.get(field) or "")
                for field in fields
            )
        )

    else:

        searchable = get_post_search_text(post)

    terms = query.split()

    return all(
        term in searchable
        for term in terms
    )


# ---------------------------------------------------------
# GET DISTINCT SUGGESTIONS FROM REAL POSTS
# WITH ACCURATE LISTING COUNTS
# ---------------------------------------------------------

def get_search_suggestions(posts, query, category=None):

    query = normalize_search_text(query)

    if not query:
        return []

    canonical = normalize_search_category(category)

    # Group suggestions by category and label
    suggestion_groups = {}

    for post in posts:

        post_category = normalize_search_category(
            post.get("category")
        )

        if not post_category:
            continue

        # Keep results inside the requested category
        if canonical and post_category != canonical:
            continue

        # Build candidate names from actual listing records
        candidates = []

        title = post.get("title")

        if post_category in ("car", "truck", "motobike"):

            # Vehicle names come from the listing title first.
            if title:
                candidates.append(title)

            # Fallback only when a listing has no title.
            elif post.get("brand") and post.get("vehicle_type"):
                candidates.append(
                    f"{post.get('brand')} {post.get('vehicle_type')}"
                )

        elif post_category == "spare_part":

            for field in [
                "part_name",
                "product_name",
                "title",
                "part_number",
                "compatible_model"
            ]:

                value = post.get(field)

                if value:
                    candidates.append(value)

        elif post_category == "accessorie":

            for field in [
                "product_name",
                "title",
                "compatible_vehicle",
                "accessory_brand"
            ]:

                value = post.get(field)

                if value:
                    candidates.append(value)

        # Avoid counting the same listing more than once
        # under the same suggestion label.
        post_id = post.get("id")

        if post_id is None:
            continue

        seen_in_post = set()

        for candidate in candidates:

            candidate = str(candidate).strip()

            if not candidate:
                continue

            normalized = normalize_search_text(candidate)

            if not normalized:
                continue

            # Every query word must match the suggestion name.
            if not all(
                term in normalized
                for term in query.split()
            ):
                continue

            key = (post_category, normalized)

            if key not in suggestion_groups:
                suggestion_groups[key] = {
                    "label": candidate,
                    "category": post_category,
                    "category_label": {
                        "car": "Cars",
                        "truck": "Trucks",
                        "motobike": "Motorbikes",
                        "spare_part": "Spare Parts",
                        "accessorie": "Accessories"
                    }.get(post_category, "Other"),
                    "post_ids": set()
                }

            if key not in seen_in_post:
                suggestion_groups[key]["post_ids"].add(
                    str(post_id)
                )

                seen_in_post.add(key)

    # Convert grouped suggestions into API response
    suggestions = []

    for group in suggestion_groups.values():

        suggestions.append({
            "label": group["label"],
            "category": group["category"],
            "category_label": group["category_label"],
            "count": len(group["post_ids"])
        })

    # Show suggestions with the most matching listings first
    suggestions.sort(
        key=lambda item: (
            -item["count"],
            item["label"].lower()
        )
    )

    return suggestions[:15]

# =========================================================
# HOMEPAGE ONLY - UNIVERSAL CATEGORY SUGGESTIONS
# =========================================================


def get_homepage_category_suggestions(posts, query):

    query = normalize_search_text(query)

    if not query:
        return []

    terms = query.split()

    category_labels = {
        "car": "Cars",
        "truck": "Trucks",
        "motobike": "Motorbikes",
        "spare_part": "Spare Parts",
        "accessorie": "Accessories"
    }

    category_matches = {
        "car": [],
        "truck": [],
        "motobike": [],
        "spare_part": [],
        "accessorie": []
    }

    # Check each published listing against the original
    # search phrase using the appropriate category fields.

    for post in posts:

        category = normalize_search_category(
            post.get("category")
        )

        if category not in category_matches:
            continue

        if category in ("car", "truck", "motobike"):

            searchable = get_post_search_text(post)

        elif category == "spare_part":

            fields = [
                "part_make",
                "compatible_model",
                "compatibility",
                "part_name",
                "part_type",
                "part_number",
                "title",
                "description"
            ]

            searchable = normalize_search_text(
                " ".join(
                    str(post.get(field) or "")
                    for field in fields
                )
            )

        else:

            fields = [
                "compatible_vehicle",
                "compatibility",
                "product_name",
                "accessory_type",
                "accessory_brand",
                "title",
                "description"
            ]

            searchable = normalize_search_text(
                " ".join(
                    str(post.get(field) or "")
                    for field in fields
                )
            )

        # Every search word must be present.
        if all(term in searchable for term in terms):
            category_matches[category].append(post)

    suggestions = []

    # Only display categories with actual matches.
    for category, matching_posts in category_matches.items():

        unique_ids = {
            str(post.get("id"))
            for post in matching_posts
            if post.get("id") is not None
        }

        count = len(unique_ids)

        if count == 0:
            continue

        suggestions.append({
            "label": f"{query.title()} {category_labels[category]}",
            "category": category,
            "category_label": category_labels[category],
            "count": count
        })

    # Add All Results only when matching listings exist.
    all_unique_ids = {
        str(post.get("id"))
        for matching_posts in category_matches.values()
        for post in matching_posts
        if post.get("id") is not None
    }

    if all_unique_ids:
        suggestions.append({
            "label": f'All results for "{query.title()}"',
            "category": "all",
            "category_label": "All Categories",
            "count": len(all_unique_ids)
        })

    suggestions.sort(
        key=lambda item: (
            item["category"] == "all",
            -item["count"],
            item["category_label"]
        )
    )

    return suggestions

# ---------------------------------------------------------
# UNIVERSAL SEARCH API
# ---------------------------------------------------------

@app.route("/motteck-search", methods=["GET"])
def motteck_search():

    try:

        query = request.args.get("q", "").strip()

        category = request.args.get("category", "all").strip()

        limit = request.args.get("limit", 60, type=int)

        limit = max(1, min(limit, 100))

        if not query:

            return jsonify({
                "success": True,
                "query": "",
                "suggestions": [],
                "results": [],
                "total": 0
            })

        # Load all published listings
        all_posts = get_all_published_search_posts()

        # Restrict category when requested
        category_posts = filter_search_posts_by_category(
            all_posts,
            category
        )

        # Generate suggestions from actual published records
        # Homepage gets universal category suggestions.
        # Category pages retain their existing suggestion behaviour.

        if category.lower() == "all":

            suggestions = get_homepage_category_suggestions(
                all_posts,
                query
            )

        else:

             suggestions = get_search_suggestions(
                 category_posts,
                 query,
                 category
            )

        # Match actual posts
        matched_posts = [
            post for post in category_posts
            if search_post_matches(post, query)
        ]

        # Newest matching posts first
        matched_posts.sort(
            key=lambda post: post.get("created_at") or "",
            reverse=True
        )

        total = len(matched_posts)

        matched_posts = matched_posts[:limit]

        # Enrich results with existing profile information
        viewer_id = None

        if session.get("user_logged_in") and session.get("user_id"):
            viewer_id = str(session["user_id"])

        matched_posts = enrich_posts_with_profiles(
            matched_posts,
            viewer_id
        )

        return jsonify({
            "success": True,
            "query": query,
            "category": category,
            "suggestions": suggestions,
            "results": matched_posts,
            "total": total
        })

    except Exception as e:

        print("MOTTECK UNIVERSAL SEARCH ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to search listings.",
            "suggestions": [],
            "results": [],
            "total": 0
        }), 500


# ---------------------------------------------------------
# SEARCH SUGGESTIONS API
# ---------------------------------------------------------

@app.route("/motteck-search-suggestions", methods=["GET"])
def motteck_search_suggestions():

    try:

        query = request.args.get("q", "").strip()

        category = request.args.get("category", "all").strip()

        if not query:
            return jsonify({
                "success": True,
                "suggestions": []
            })

        posts = get_all_published_search_posts()

        # HOMEPAGE UNIVERSAL SUGGESTIONS
        if category.lower() == "all":

            suggestions = get_homepage_category_suggestions(
                posts,
                query
            )
            
        # CATEGORY PAGE SUGGESTIONS
        else:

            category_posts = filter_search_posts_by_category(
                posts,
                category
            )

            suggestions = get_search_suggestions(
                category_posts,
                query,
                category
            )

        return jsonify({
            "success": True,
            "suggestions": suggestions
        })

    except Exception as e:

        print("MOTTECK SEARCH SUGGESTIONS ERROR:", repr(e))

        return jsonify({
            "success": False,
            "suggestions": []
        }), 500


# ================= ADD POST =================
@app.route('/add_post', methods=['POST'])
def add_post():

    import os
    import requests

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "unauthorized"
        }), 403

    try:
        category = request.form.get("category")
        title = request.form.get("title")
        description = request.form.get("description")

        image_file = request.files.get("image")
        image_url = None

        # ================= CLOUDFLARE IMAGES UPLOAD =================
        if image_file and image_file.filename:

            cloudflare_account_id = os.getenv(
                "CLOUDFLARE_ACCOUNT_ID"
            )
            cloudflare_api_token = os.getenv(
                "CLOUDFLARE_IMAGES_API_TOKEN"
            )
            delivery_url = os.getenv(
                "CLOUDFLARE_IMAGES_DELIVERY_URL"
            )

            if not all([
                cloudflare_account_id,
                cloudflare_api_token,
                delivery_url
            ]):
                return jsonify({
                    "success": False,
                    "error": "Cloudflare Images is not configured."
                }), 500

            upload_url = (
                "https://api.cloudflare.com/client/v4/accounts/"
                f"{cloudflare_account_id}/images/v1"
            )

            headers = {
                "Authorization": f"Bearer {cloudflare_api_token}"
            }

            upload_response = requests.post(
                upload_url,
                headers=headers,
                files={
                    "file": (
                        image_file.filename,
                        image_file.stream,
                        image_file.mimetype
                    )
                },
                timeout=60
            )

            upload_response.raise_for_status()
            upload_result = upload_response.json()

            if not upload_result.get("success"):
                app.logger.error(
                    "Cloudflare upload failed: %s",
                    upload_result.get("errors")
                )

                return jsonify({
                    "success": False,
                    "error": "Image upload failed."
                }), 500

            image_id = upload_result["result"]["id"]

            image_url = (
                f"{delivery_url.rstrip('/')}/{image_id}"
            )

        # ================= SPONSORED POST SETTINGS =================
        is_sponsored = bool(
            request.form.get("is_sponsored")
        )

        sponsored_until = None

        # Default sponsored duration: 30 days
        if is_sponsored:
            sponsored_until = (
                datetime.utcnow() + timedelta(days=30)
            ).isoformat()

        # ================= CREATE POST =================
        new_post = {
            "user_id": session.get("user_id"),
            "category": category,
            "title": title,
            "image_url": image_url,
            "description": description,
            "likes": 0,
            "views": 0,
            "created_at": datetime.utcnow().isoformat(),
            "is_featured": bool(
                request.form.get("is_featured")
            ),
            "is_sponsored": is_sponsored,
            "sponsored_until": sponsored_until,
            "ad_clicks": 0,
            "ad_views": 0,
            "ad_earnings": 0
        }

        response = (
            supabase.table("posts")
            .insert(new_post)
            .execute()
        )

        return jsonify({
            "success": bool(response.data)
        })

    except Exception:
        app.logger.exception("Error adding post")

        return jsonify({
            "success": False,
            "error": "Unable to add post. Please try again."
        }), 500


# =========================================================
# SAVE / UNSAVE POST
# =========================================================

@app.route("/toggle-save/<int:post_id>", methods=["POST"])
def toggle_save_post(post_id):

    if not session.get("user_logged_in"):
        return jsonify({
            "success": False,
            "error": "Please log in to save listings."
        }), 401

    user_id = session.get("user_id")

    try:

        # Check that listing exists
        post_response = (
            supabase.table("posts")
            .select("id")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not post_response.data:
            return jsonify({
                "success": False,
                "error": "Listing not found."
            }), 404

        # Check whether already saved
        existing = (
            supabase.table("saved_posts")
            .select("id")
            .eq("user_id", user_id)
            .eq("post_id", post_id)
            .limit(1)
            .execute()
        )

        if existing.data:

            supabase.table("saved_posts") \
                .delete() \
                .eq("user_id", user_id) \
                .eq("post_id", post_id) \
                .execute()

            return jsonify({
                "success": True,
                "saved": False
            })

        # Save listing
        supabase.table("saved_posts").insert({
            "user_id": user_id,
            "post_id": post_id
        }).execute()

        return jsonify({
            "success": True,
            "saved": True
        })

    except Exception as e:

        print("SAVE POST ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to save listing."
        }), 500

# =========================================================
# ANALYTICS DASHBOARD - SUPABASE DATA
# =========================================================

@app.route("/analytics")
def analytics():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    from datetime import datetime, timedelta, timezone

    try:

        # -------------------------------------------------
        # DATE FILTER
        # -------------------------------------------------

        try:
            period = int(request.args.get("period", 30))
        except (TypeError, ValueError):
            period = 30

        if period not in [7, 30, 90, 365]:
            period = 30

        start_date = (
            datetime.now(timezone.utc) -
            timedelta(days=period)
        ).isoformat()

        # -------------------------------------------------
        # LOAD SUPABASE TABLES
        # -------------------------------------------------

        def load_table(table_name):

            result = (
                supabase
                .table(table_name)
                .select("*")
                .gte("created_at", start_date)
                .order("created_at", desc=True)
                .execute()
            )

            return result.data or []

        profiles = load_table("profiles")
        posts = load_table("posts")
        submissions = load_table("post_submissions")
        orders = load_table("orders")
        requests_data = load_table("motteck_requests")
        invoices = load_table("invoices")
        banners = load_table("banner_ads")

        # -------------------------------------------------
        # SAFE STATUS COUNT
        # -------------------------------------------------

        def count_status(records, field, status):

            return sum(
                1 for item in records
                if str(item.get(field) or "").lower() == status
            )

        # -------------------------------------------------
        # USER ANALYTICS
        # -------------------------------------------------

        total_users = len(profiles)

        active_users = sum(
            1 for user in profiles
            if user.get("is_active") is True
        )

        business_users = sum(
            1 for user in profiles
            if str(user.get("account_type") or "").lower()
            == "business"
        )

        # -------------------------------------------------
        # LISTING ANALYTICS
        # -------------------------------------------------

        total_published = len(posts)

        pending_posts = count_status(
            submissions, "status", "pending"
        )

        rejected_posts = count_status(
            submissions, "status", "rejected"
        )

        approved_submissions = count_status(
            submissions, "status", "approved"
        )

        featured_posts = sum(
            1 for post in posts
            if post.get("is_featured") is True
        )

        sponsored_posts = sum(
            1 for post in posts
            if post.get("is_sponsored") is True
        )

        promoted_posts = featured_posts + sponsored_posts

        total_views = sum(
            int(post.get("views") or 0)
            for post in posts
        )

        total_likes = sum(
            int(post.get("likes") or 0)
            for post in posts
        )

        # -------------------------------------------------
        # BUY NOW ANALYTICS
        # -------------------------------------------------

        total_orders = len(orders)

        paid_orders = count_status(
            orders, "payment_status", "paid"
        )

        unpaid_orders = count_status(
            orders, "payment_status", "unpaid"
        )

        # -------------------------------------------------
        # REQUEST MOTTECK ANALYTICS
        # -------------------------------------------------

        total_requests = len(requests_data)

        # -------------------------------------------------
        # INVOICE ANALYTICS
        # -------------------------------------------------

        total_invoices = len(invoices)

        paid_invoices = [
            invoice for invoice in invoices
            if str(
                invoice.get("payment_status") or ""
            ).lower() == "paid"
        ]

        unpaid_invoices = count_status(
            invoices, "payment_status", "unpaid"
        )

        def safe_amount(value):

            try:
                return float(value or 0)
            except (TypeError, ValueError):
                return 0.0

        paid_invoice_value = sum(
            safe_amount(invoice.get("total_amount"))
            for invoice in paid_invoices
        )

        # -------------------------------------------------
        # MOTTECK REVENUE
        # -------------------------------------------------
        # Buy Now: 2% commission.
        # Request Motteck: full confirmed request fee.
        # Other advertising fees will be mapped when
        # their actual invoice source values are confirmed.
        #
        # Current trial invoices are unpaid, so they
        # contribute zero revenue.

        motteck_revenue = 0.0

        for invoice in paid_invoices:

            source = str(
                invoice.get("source") or ""
            ).lower()

            amount = safe_amount(
                invoice.get("total_amount")
            )

            if source == "buy_now":

                motteck_revenue += amount * 0.02

            elif source == "motteck_request":

                motteck_revenue += amount

        # -------------------------------------------------
        # BANNER ANALYTICS
        # -------------------------------------------------

        total_banners = len(banners)

        active_banners = count_status(
            banners, "status", "active"
        )

        draft_banners = count_status(
            banners, "status", "draft"
        )

        # -------------------------------------------------
        # CATEGORY ANALYTICS
        # -------------------------------------------------

        category_stats = {}

        for post in posts:

            category = (
                post.get("category") or "unknown"
            )

            category_stats[category] = (
                category_stats.get(category, 0) + 1
            )

        # -------------------------------------------------
        # RECENT ACTIVITY
        # -------------------------------------------------

        recent_activity = []

        def add_activity(records, activity_type, title_field):

            for item in records:

                created_at = item.get("created_at")

                if not created_at:
                    continue

                title = (
                    item.get(title_field)
                    or item.get("full_name")
                    or item.get("business_name")
                    or item.get("invoice_number")
                    or item.get("request_number")
                    or activity_type
                )

                recent_activity.append({

                    "type": activity_type,

                    "title": str(title),

                    "status": str(
                        item.get("status")
                        or item.get("payment_status")
                        or item.get("order_status")
                        or "recorded"
                    ),

                    "created_at": created_at

                })

        add_activity(profiles, "User", "full_name")
        add_activity(posts, "Published listing", "title")
        add_activity(submissions, "Submission", "title")
        add_activity(orders, "Buy Now order", "product_name")
        add_activity(requests_data, "Request Motteck", "request_number")
        add_activity(invoices, "Invoice", "invoice_number")
        add_activity(banners, "Banner advertisement", "title")

        recent_activity.sort(
            key=lambda item: item["created_at"],
            reverse=True
        )

        recent_activity = recent_activity[:20]

        # -------------------------------------------------
        # TOP POSTS
        # -------------------------------------------------

        top_posts = sorted(
            posts,
            key=lambda post: (
                int(post.get("views") or 0) +
                int(post.get("likes") or 0)
            ),
            reverse=True
        )[:5]

        # -------------------------------------------------
        # RESPONSE
        # -------------------------------------------------

        return jsonify({

            "success": True,

            "period": period,

            "users": {
                "total": total_users,
                "active": active_users,
                "business": business_users
            },

            "listings": {
                "published": total_published,
                "pending": pending_posts,
                "approved": approved_submissions,
                "rejected": rejected_posts,
                "featured": featured_posts,
                "sponsored": sponsored_posts,
                "promoted": promoted_posts,
                "views": total_views,
                "likes": total_likes
            },

            "orders": {
                "total": total_orders,
                "paid": paid_orders,
                "unpaid": unpaid_orders
            },

            "requests": {
                "total": total_requests
            },

            "invoices": {
                "total": total_invoices,
                "paid": len(paid_invoices),
                "unpaid": unpaid_invoices,
                "paid_invoice_value": paid_invoice_value
            },

            "revenue": motteck_revenue,

            "banners": {
                "total": total_banners,
                "active": active_banners,
                "draft": draft_banners
            },

            "category_stats": category_stats,

            "top_posts": top_posts,

            "recent_activity": recent_activity

        })

    except Exception as e:

        app.logger.exception("ANALYTICS ERROR")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# ================= EDIT POST =================
@app.route('/edit_post/<int:post_id>', methods=['POST'])
def edit_post(post_id):

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "unauthorized"
        }), 403

    try:
        title = request.form.get("title")
        description = request.form.get("description")
        category = request.form.get("category")

        is_featured = bool(request.form.get("is_featured"))
        is_sponsored = bool(request.form.get("is_sponsored"))

        image_file = request.files.get("image")

        update_data = {
            "title": title,
            "description": description,
            "category": category,
            "is_featured": is_featured,
            "is_sponsored": is_sponsored
        }

        # Optional image update using Cloudflare Images
        if image_file and image_file.filename:

            import os
            import requests

            cloudflare_account_id = os.getenv(
                "CLOUDFLARE_ACCOUNT_ID"
            )
            cloudflare_api_token = os.getenv(
                "CLOUDFLARE_IMAGES_API_TOKEN"
            )

            if not cloudflare_account_id or not cloudflare_api_token:
                return jsonify({
                    "success": False,
                    "error": "Cloudflare Images is not configured."
                }), 500

            upload_url = (
                f"https://api.cloudflare.com/client/v4/accounts/"
                f"{cloudflare_account_id}/images/v1"
            )

            headers = {
                "Authorization": f"Bearer {cloudflare_api_token}"
            }

            upload_response = requests.post(
                upload_url,
                headers=headers,
                files={
                    "file": (
                        image_file.filename,
                        image_file.stream,
                        image_file.mimetype
                    )
                },
                timeout=60
            )

            upload_response.raise_for_status()
            upload_result = upload_response.json()

            if not upload_result.get("success"):
                return jsonify({
                    "success": False,
                    "error": "Cloudflare image upload failed."
                }), 500

            image_id = upload_result["result"]["id"]

            # Configure this delivery URL using your Cloudflare
            # Images delivery variant.
            delivery_url = os.getenv(
                "CLOUDFLARE_IMAGES_DELIVERY_URL"
            )

            if not delivery_url:
                return jsonify({
                    "success": False,
                    "error": (
                        "Set CLOUDFLARE_IMAGES_DELIVERY_URL "
                        "in your environment variables."
                    )
                }), 500

            update_data["image_url"] = (
                f"{delivery_url.rstrip('/')}/{image_id}"
            )

        supabase.table("posts") \
            .update(update_data) \
            .eq("id", post_id) \
            .execute()

        return jsonify({
            "success": True
        })

    except Exception as e:
        app.logger.exception("Error editing post")

        return jsonify({
            "success": False,
            "error": "Unable to update post. Please try again."
        }), 500


# =========================================================
# SINGLE POST
# =========================================================

@app.route("/post/<int:post_id>")
def single_post(post_id):

    try:

        # =========================================
        # GET POST
        # =========================================

        response = (
            supabase
            .table("posts")
            .select("*")
            .eq("id", post_id)
            .execute()
        )

        if not response.data:
            return "Post not found", 404

        post = response.data[0]

        # Hide expired normal vehicle listings from public access.
        now = datetime.now(timezone.utc)

        if not is_public_listing_active(post, now):
            return "This listing has expired.", 404
        
        # =====================================================
        # RELATED LISTINGS
        # =====================================================

        import re

        current_category = (post.get("category") or "").lower()

        category_groups = {
            "car": ["car"],
            "truck": ["truck"],
            "bike": ["bike", "bikes", "motobike", "motorbike"],
            "accessorie": ["accessorie", "accessory", "accessories"],
            "spare_part": ["spare_part", "sparepart"]
        }

        if current_category == "car":
            category_values = category_groups["car"]
            related_heading = "Related Cars"

        elif current_category == "truck":
            category_values = category_groups["truck"]
            related_heading = "Related Trucks"

        elif current_category in ["bike", "bikes", "motobike", "motorbike"]:
            category_values = category_groups["bike"]
            related_heading = "Related Bikes"

        elif current_category in ["accessorie", "accessory", "accessories"]:
            category_values = category_groups["accessorie"]
            related_heading = "Related Accessories"

        elif current_category in ["spare_part", "sparepart"]:
            category_values = category_groups["spare_part"]
            related_heading = "Related Spare Parts"

        else:
            category_values = []
            related_heading = "Related Listings"


        def normalize_related_value(value):
            if not value:
                return ""

            return " ".join(
                re.findall(r"[a-z0-9]+", str(value).lower())
            )


        def get_vehicle_title_key(title):
            words = re.findall(r"[a-z0-9]+", (title or "").lower())

            # Ignore years so 2018 and 2020 models can match.
            words = [
                word for word in words
                if not re.fullmatch(r"(19|20)\d{2}", word)
            ]

            # Ignore common listing words.
            ignored_words = {
                "for", "sale", "selling", "available",
                "used", "new", "clean", "foreign",
                "imported", "locally", "registered"
            }

            words = [
                word for word in words
                if word not in ignored_words
            ]

            # First two meaningful words identify make and model.
            return " ".join(words[:2])


        related_posts = []

        if category_values:

            related_response = (
                supabase.table("posts")
                .select("*")
                .in_("category", category_values)
                .neq("id", post_id)
                .order("created_at", desc=True)
                .limit(100)
                .execute()
            )

            candidates = [
                item
                for item in (related_response.data or [])
                if is_public_listing_active(item, now)
            ]


            # VEHICLES: Match make and model from the title.
            if current_category in ["car", "truck", "bike", "bikes", "motobike", "motorbike"]:

                current_key = get_vehicle_title_key(post.get("title"))

                if current_key:
                    related_posts = [
                        item for item in candidates
                        if get_vehicle_title_key(item.get("title")) == current_key
                    ]


            # ACCESSORIES: Match compatible vehicle first.
            elif current_category in ["accessorie", "accessory", "accessories"]:

                current_vehicle = normalize_related_value(
                    post.get("compatible_vehicle")
                )

                current_type = normalize_related_value(
                    post.get("accessory_type")
                )

                current_brand = normalize_related_value(
                    post.get("accessory_brand")
                )

                related_posts = [
                    item for item in candidates
                    if (
                        current_vehicle and
                        normalize_related_value(item.get("compatible_vehicle")) == current_vehicle
                    )
                    or (
                        not current_vehicle and
                        current_type and
                        normalize_related_value(item.get("accessory_type")) == current_type
                    )
                    or (
                        not current_vehicle and
                        not current_type and
                        current_brand and
                        normalize_related_value(item.get("accessory_brand")) == current_brand
                    )
                ]


            # SPARE PARTS: Match compatible model or part name.
            elif current_category in ["spare_part", "sparepart"]:

                current_model = normalize_related_value(
                    post.get("compatible_model")
                )

                current_part = normalize_related_value(
                    post.get("part_name")
                )

                related_posts = [
                    item for item in candidates
                    if (
                        current_model and
                        normalize_related_value(item.get("compatible_model")) == current_model
                    )
                    or (
                        not current_model and
                        current_part and
                        normalize_related_value(item.get("part_name")) == current_part
                    )
                ]


            # Maximum of 8 related listings.
            related_posts = related_posts[:8]


            # Attach seller profile information.
            seller_ids = list({
                item.get("user_id")
                for item in related_posts
                if item.get("user_id")
            })

            seller_profiles = {}

            if seller_ids:

                profiles_response = (
                    supabase.table("profiles")
                    .select(
                        "id,full_name,business_name,profile_image,"
                        "phone,business_phone"
                    )
                    .in_("id", seller_ids)
                    .execute()
                )

                seller_profiles = {
                    profile["id"]: profile
                    for profile in (profiles_response.data or [])
                }


            for item in related_posts:

                seller = seller_profiles.get(item.get("user_id"), {})

                item["full_name"] = seller.get("full_name")
                item["business_name"] = seller.get("business_name")
                item["profile_image"] = seller.get("profile_image")
                item["phone"] = seller.get("phone") or ""
                item["business_phone"] = seller.get("business_phone") or ""

        # =========================================
        # GET AUTHOR / BUSINESS PROFILE
        # =========================================

        author_id = post.get("user_id")

        if author_id:

            profile_response = (
                supabase
                .table("profiles")
                .select(
                    "id,full_name,account_type,"
                    "profile_image,business_name,bio,is_verified,"
                    "phone,business_phone,"
                    "business_location,business_town"
                )
                .eq("id", author_id)
                .limit(1)
                .execute()
            )

            profile = (
                profile_response.data[0]
                if profile_response.data
                else {}
            )

            post["full_name"] = profile.get("full_name")
            post["business_name"] = profile.get("business_name")
            post["account_type"] = profile.get("account_type")
            post["profile_image"] = profile.get("profile_image")

            # Seller contact information
            post["phone"] = profile.get("phone") or ""
            post["business_phone"] = profile.get("business_phone") or ""

            post["bio"] = profile.get("bio")
            post["is_verified"] = profile.get("is_verified", False)

            post["business_phone"] = profile.get(
                "business_phone"
            )

            post["business_location"] = profile.get(
                "business_location"
            )

            post["business_town"] = profile.get(
                "business_town"
            )

        else:

            post["full_name"] = None
            post["business_name"] = None
            post["account_type"] = None
            post["profile_image"] = None
            post["bio"] = None
            post["is_verified"] = False
            post["business_phone"] = None
            post["business_location"] = None
            post["business_town"] = None


        # =========================================
        # TIME AGO
        # =========================================

        post["time_ago"] = time_ago(
            post.get("created_at", "")
        )


        # =========================================
        # BUY NOW
        #
        # Only spare_part and Accessorie
        # =========================================

        buy_action = request.args.get("buy")

        if buy_action == "now":

            category = (
                post.get("category")
                or ""
            ).strip()

            if category not in (
                "spare_part",
                "Accessorie"
            ):

                flash(
                    "Buy Now is only available for spare parts and accessories.",
                    "error"
                )

                return redirect(
                    url_for(
                        "single_post",
                        post_id=post_id
                    )
                )


            if not session.get("user_logged_in"):

                flash(
                    "Please log in to continue with your purchase.",
                    "error"
                )

                return redirect(
                    url_for(
                        "login_user",
                        next=request.full_path
                    )
                )


            return redirect(
                url_for(
                    "checkout",
                    post_id=post_id
                )
            )




        # =========================================
        # REQUEST MOTTECK
        #
        # Allow logged-in and logged-out customers.
        # Do NOT create a lead here.
        # Just open the request form.
        # =========================================

        request_action = request.args.get("request")
        
        if request_action == "motteck":

            return redirect(
                url_for(
                    "request_motteck",
                    post_id=post_id
                )
            )



        # =========================================
        # NORMAL SINGLE POST PAGE
        # =========================================

        return render_template(
            "single_post.html",
            post=post,
            related_posts=related_posts,
            related_heading=related_heading
        )


    except Exception as e:

        print(
            "SINGLE POST ERROR:",
            repr(e)
        )

        return "Unable to load post.", 500

# ================= LIKE =================
@app.route('/like/<int:post_id>', methods=['POST'])
def like_post(post_id):

    try:
        response = supabase.table("posts")\
            .select("likes")\
            .eq("id", post_id)\
            .execute()

        if not response.data:
            return jsonify({"success": False}), 404

        current = response.data[0]["likes"] or 0

        supabase.table("posts").update({
            "likes": current + 1
        }).eq("id", post_id).execute()

        return jsonify({
            "success": True,
            "likes": current + 1
        })

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ================= VIEW POST =================

@app.route('/view/<int:post_id>', methods=['POST'])
def view_post(post_id):

    try:

        if "viewed_posts" not in session:
            session["viewed_posts"] = []

        viewed_posts = [
            int(pid) for pid in session.get("viewed_posts", [])
        ]

        response = (
            supabase.table("posts")
            .select("views,is_sponsored,ad_views")
            .eq("id", post_id)
            .execute()
        )

        if not response.data:
            return jsonify({"success": False}), 404

        row = response.data[0]

        current_views = row.get("views") or 0
        ad_views = row.get("ad_views") or 0

        # =========================================
        # COUNT ONLY THE FIRST VIEW PER SESSION
        # =========================================

        if post_id not in viewed_posts:

            update_data = {
                "views": current_views + 1
            }

            # COUNT SPONSORED AD VIEW
            if row.get("is_sponsored"):

                update_data["ad_views"] = ad_views + 1

            (
                supabase.table("posts")
                .update(update_data)
                .eq("id", post_id)
                .execute()
            )

            viewed_posts.append(post_id)

            session["viewed_posts"] = viewed_posts

            session.modified = True

            current_views += 1

            if row.get("is_sponsored"):
                ad_views += 1

        return jsonify({
            "success": True,
            "views": current_views
        })

    except Exception as e:

        print("VIEW TRACKING ERROR:", repr(e))

        return jsonify({
            "success": False
        }), 500



# =================ADMIN DELETE POST =================
@app.route('/delete_post/<int:post_id>', methods=['DELETE'])
def admin_delete_post(post_id):

    if not session.get("logged_in"):
        return jsonify({"success": False}), 403

    try:
        supabase.table("posts")\
            .delete()\
            .eq("id", post_id)\
            .execute()

        return jsonify({"success": True})

    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        })

# ================= NOTIFICATIONS =================
@app.route("/notifications")
def notifications():

    if not session.get("user_logged_in"):
        flash("Please log in first.", "error")
        return redirect(url_for("login_user"))

    user_id = session.get("user_id")

    try:

        response = (
            supabase
            .table("notifications")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )

        notification_list = response.data or []

        unread_count = sum(
            1
            for notification in notification_list
            if not notification.get("is_read")
        )

        return render_template(
            "notifications.html",
            notifications=notification_list,
            unread_count=unread_count
        )

    except Exception as e:

        print("NOTIFICATIONS ERROR:", repr(e))

        return render_template(
            "notifications.html",
            notifications=[],
            unread_count=0
        )
# ================= MARK NOTIFICATIONS AS READ =================
@app.route("/notifications/read/<int:notification_id>", methods=["POST"])
def mark_notification_read(notification_id):

    if not session.get("user_logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 403

    user_id = session.get("user_id")

    try:

        supabase.table("notifications") \
            .update({
                "is_read": True
            }) \
            .eq("id", notification_id) \
            .eq("user_id", user_id) \
            .execute()

        return jsonify({
            "success": True
        })

    except Exception as e:

        print("MARK NOTIFICATION READ ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

@app.route("/toggle-follow/<user_id>", methods=["POST"])
def toggle_follow(user_id):
    try:
        # User must be logged in
        if not session.get("user_logged_in") or not session.get("user_id"):
            return jsonify({
                "success": False,
                "login_required": True
            }), 401

        follower_id = str(session["user_id"])
        following_id = str(user_id)

        # Prevent following yourself
        if follower_id == following_id:
            return jsonify({
                "success": False,
                "error": "You cannot follow yourself."
            }), 400

        # Make sure the account exists
        target_response = (
            supabase
            .table("profiles")
            .select("id")
            .eq("id", following_id)
            .limit(1)
            .execute()
        )

        if not target_response.data:
            return jsonify({
                "success": False,
                "error": "User not found."
            }), 404

        # Check whether the relationship already exists
        existing_response = (
            supabase
            .table("follows")
            .select("id")
            .eq("follower_id", follower_id)
            .eq("following_id", following_id)
            .limit(1)
            .execute()
        )

        existing = (
            existing_response.data[0]
            if existing_response.data
            else None
        )

        # Already following -> UNFOLLOW
        if existing:
            (
                supabase
                .table("follows")
                .delete()
                .eq("id", existing["id"])
                .execute()
            )

            return jsonify({
                "success": True,
                "following": False
            })

        # Not following -> FOLLOW
        (
            supabase
            .table("follows")
            .insert({
                "follower_id": follower_id,
                "following_id": following_id
            })
            .execute()
        )

        return jsonify({
            "success": True,
            "following": True
        })

    except Exception as e:
        print("TOGGLE FOLLOW ERROR:", e)

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# ---------------------------------------------------------
# MOTTECK GUEST ORDER ENQUIRIES
# ---------------------------------------------------------

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[]
)



# =========================================================
# MOTTECK ADMIN - UPDATE GUEST ORDER ENQUIRY STATUS
# =========================================================

@app.route("/admin/order-enquiry-status", methods=["POST"])
def admin_update_order_enquiry_status():

    if not session.get("logged_in"):
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}

    enquiry_id = data.get("id")
    new_status = data.get("status")

    allowed_statuses = {
        "pending",
        "awaiting_confirmation",
        "awaiting_payment",
        "converted",
        "cancelled"
    }

    try:
        enquiry_id = int(enquiry_id)

        if enquiry_id < 1:
            raise ValueError

    except (ValueError, TypeError):
        return jsonify({
            "success": False,
            "error": "Invalid enquiry ID."
        }), 400

    if new_status not in allowed_statuses:
        return jsonify({
            "success": False,
            "error": "Invalid enquiry status."
        }), 400

    try:
        response = (
            supabase
            .table("order_enquiries")
            .update({"status": new_status})
            .eq("id", enquiry_id)
            .execute()
        )

        if not response.data:
            return jsonify({
                "success": False,
                "error": "Order enquiry not found."
            }), 404

        return jsonify({
            "success": True,
            "message": "Enquiry status updated successfully.",
            "enquiry": response.data[0]
        })

    except Exception as e:

        print("ADMIN ORDER ENQUIRY STATUS ERROR:", e)

        return jsonify({
            "success": False,
            "error": "Unable to update enquiry status."
        }), 500

# =========================================================
# MOTTECK ADMIN - LOAD GUEST ORDER ENQUIRIES
# =========================================================

@app.route("/admin/order-enquiries", methods=["GET"])
def admin_order_enquiries():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 401

    try:
        response = (
            supabase
            .table("order_enquiries")
            .select("*")
            .order("created_at", desc=True)
            .limit(500)
            .execute()
        )

        return jsonify({
            "success": True,
            "enquiries": response.data or []
        })

    except Exception as e:

        print("ADMIN ORDER ENQUIRIES ERROR:", e)

        return jsonify({
            "success": False,
            "error": "Unable to load order enquiries."
        }), 500


# =========================================================
# GUEST ORDER ENQUIRY ROUTE
# =========================================================

@app.route(
    "/order-enquiry/<int:post_id>",
    methods=["GET", "POST"]
)
@limiter.limit("5 per hour")
def order_enquiry(post_id):

    # ---------------------------------------------
    # LOGGED-IN USERS
    # ---------------------------------------------

    if session.get("user_logged_in"):

        return redirect(
            f"/post/{post_id}?buy=now"
        )


    # ---------------------------------------------
    # FETCH SELECTED PRODUCT FROM SUPABASE
    # ---------------------------------------------

    try:

        post_response = (
            supabase
            .table("posts")
            .select("*")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not post_response.data:

            return "Product not found.", 404

        post = post_response.data[0]

    except Exception as e:

        print("ORDER ENQUIRY PRODUCT ERROR:", e)

        return "Unable to load the selected product.", 500


    # ---------------------------------------------
    # IDENTIFY PRODUCT CATEGORY
    # ---------------------------------------------

    raw_category = (
        post.get("category")
        or ""
    ).strip().lower()

    if raw_category in (
        "accessorie",
        "accessory",
        "accessories"
    ):

        product_category = "accessorie"

    elif raw_category in (
        "spare_part",
        "spare parts",
        "sparepart",
        "spareparts"
    ):

        product_category = "spare_part"

    else:

        return "This product is not available for guest ordering.", 400


    # ---------------------------------------------
    # IDENTIFY PRODUCT NAME
    # ---------------------------------------------

    product_name = (
        post.get("title")
        or post.get("name")
        or post.get("product_name")
        or post.get("description")
        or f"Product #{post_id}"
    )


    # ---------------------------------------------
    # GET CSRF TOKEN
    # ---------------------------------------------

    if "order_enquiry_csrf" not in session:

        session["order_enquiry_csrf"] = secrets.token_urlsafe(32)


    # ---------------------------------------------
    # DISPLAY FORM
    # ---------------------------------------------

    if request.method == "GET":

        return render_template(
            "order_enquiry.html",
            product_id=post_id,
            product_name=product_name,
            product_category=product_category,
            csrf_token=session["order_enquiry_csrf"],
            submission_token=uuid.uuid4().hex
        )


    # =====================================================
    # POST - PROCESS ENQUIRY
    # =====================================================

    # ---------------------------------------------
    # CSRF VALIDATION
    # ---------------------------------------------

    submitted_csrf = request.form.get(
        "csrf_token",
        ""
    )

    saved_csrf = session.get(
        "order_enquiry_csrf",
        ""
    )

    if not saved_csrf or not secrets.compare_digest(
        submitted_csrf,
        saved_csrf
    ):

        abort(
            400,
            description="Invalid form session. Please reload the page."
        )


    # ---------------------------------------------
    # HONEYPOT
    # ---------------------------------------------

    if request.form.get("website", "").strip():

        abort(400)


    # ---------------------------------------------
    # CUSTOMER DETAILS
    # ---------------------------------------------

    full_name = request.form.get(
        "full_name", ""
    ).strip()

    phone = request.form.get(
        "phone", ""
    ).strip()

    email = request.form.get(
        "email", ""
    ).strip()

    county = request.form.get(
        "county", ""
    ).strip()

    town = request.form.get(
        "town", ""
    ).strip()

    delivery_address = request.form.get(
        "delivery_address", ""
    ).strip()

    message = request.form.get(
        "message", ""
    ).strip()

    submission_token = request.form.get(
        "submission_token", ""
    ).strip()


    # ---------------------------------------------
    # PRODUCT REQUIREMENTS
    # ---------------------------------------------

    preferred_size = request.form.get(
        "preferred_size", ""
    ).strip()

    preferred_colour = request.form.get(
        "preferred_colour", ""
    ).strip()

    vehicle_type = request.form.get(
        "vehicle_type", ""
    ).strip()

    vehicle_make = request.form.get(
        "vehicle_make", ""
    ).strip()

    vehicle_model = request.form.get(
        "vehicle_model", ""
    ).strip()

    vehicle_year = request.form.get(
        "vehicle_year", ""
    ).strip()

    engine_details = request.form.get(
        "engine_details", ""
    ).strip()

    part_number = request.form.get(
        "part_number", ""
    ).strip()

    chassis_number = request.form.get(
        "chassis_number", ""
    ).strip()


    # ---------------------------------------------
    # QUANTITY VALIDATION
    # ---------------------------------------------

    try:

        quantity = int(
            request.form.get("quantity", "1")
        )

        if quantity < 1 or quantity > 999:

            raise ValueError

    except (ValueError, TypeError):

        flash(
            "Please enter a valid quantity.",
            "error"
        )

        return redirect(
            url_for("order_enquiry", post_id=post_id)
        )


    # ---------------------------------------------
    # REQUIRED CUSTOMER FIELDS
    # ---------------------------------------------

    if not all([
        full_name,
        phone,
        county,
        town
    ]):

        flash(
            "Please complete all required fields.",
            "error"
        )

        return redirect(
            url_for("order_enquiry", post_id=post_id)
        )


    # ---------------------------------------------
    # LENGTH VALIDATION
    # ---------------------------------------------

    field_lengths = {
        "full_name": (full_name, 100),
        "phone": (phone, 20),
        "email": (email, 120),
        "county": (county, 80),
        "town": (town, 100),
        "delivery_address": (delivery_address, 500),
        "message": (message, 1000),
        "preferred_size": (preferred_size, 100),
        "preferred_colour": (preferred_colour, 80),
        "vehicle_type": (vehicle_type, 50),
        "vehicle_make": (vehicle_make, 100),
        "vehicle_model": (vehicle_model, 100),
        "vehicle_year": (vehicle_year, 4),
        "engine_details": (engine_details, 100),
        "part_number": (part_number, 100),
        "chassis_number": (chassis_number, 100)
    }

    for field_name, (field_value, max_length) in field_lengths.items():

        if len(field_value) > max_length:

            abort(
                400,
                description=f"{field_name} is too long."
            )


    # ---------------------------------------------
    # PHONE VALIDATION
    # ---------------------------------------------

    if not re.fullmatch(
        r"[0-9+() .-]{7,20}",
        phone
    ):

        flash(
            "Please enter a valid phone number.",
            "error"
        )

        return redirect(
            url_for("order_enquiry", post_id=post_id)
        )


    # ---------------------------------------------
    # EMAIL VALIDATION
    # ---------------------------------------------

    if email and not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        email
    ):

        flash(
            "Please enter a valid email address.",
            "error"
        )

        return redirect(
            url_for("order_enquiry", post_id=post_id)
        )


    # ---------------------------------------------
    # SUBMISSION TOKEN VALIDATION
    # ---------------------------------------------

    if not re.fullmatch(
        r"[a-f0-9]{32}",
        submission_token
    ):

        abort(400)



    # =====================================================
    # SAVE ENQUIRY TO SUPABASE
    # =====================================================

    try:

        enquiry_data = {
            "submission_token": submission_token,

            "product_id": post_id,
            "product_name": product_name,
            "product_category": product_category,

            "full_name": full_name,
            "phone": phone,
            "email": email,

            "county": county,
            "town": town,
            "delivery_address": delivery_address,
            "message": message,

            "quantity": quantity,

            "preferred_size": preferred_size,
            "preferred_colour": preferred_colour,

            "vehicle_type": vehicle_type,
            "vehicle_make": vehicle_make,
            "vehicle_model": vehicle_model,
            "vehicle_year": vehicle_year,
            "engine_details": engine_details,
            "part_number": part_number,
            "chassis_number": chassis_number,

            "status": "pending"
        }

        supabase.table("order_enquiries").insert(
            enquiry_data
        ).execute()


    except Exception as e:

        error_message = str(e)

        # ---------------------------------------------
        # PREVENT DUPLICATE SUBMISSIONS
        # ---------------------------------------------

        if (
            "23505" in error_message
            or "duplicate key" in error_message.lower()
            or "unique constraint" in error_message.lower()
        ):

            flash(
                "This enquiry has already been received.",
                "success"
            )

            return redirect(
                url_for("order_enquiry", post_id=post_id)
            )

        print("ORDER ENQUIRY SUPABASE ERROR:", e)

        flash(
            "We could not submit your enquiry. Please try again.",
            "error"
        )

        return redirect(
            url_for("order_enquiry", post_id=post_id)
        )



    # ---------------------------------------------
    # SUCCESS
    # ---------------------------------------------

    flash(
        "Your enquiry has been submitted. MOTTECK will contact you shortly.",
        "success"
    )

    session["order_enquiry_csrf"] = secrets.token_urlsafe(32)

    return redirect(
        url_for("order_enquiry", post_id=post_id)
    )

 # =================  checkout orders =================
@app.route("/admin/checkout-orders", methods=["GET"])
def admin_checkout_orders():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 401

    try:

        response = (
            supabase
            .table("orders")
            .select("*")
            .order("created_at", desc=True)
            .limit(500)
            .execute()
        )

        return jsonify({
            "success": True,
            "orders": response.data or []
        })

    except Exception as e:

        print("ADMIN CHECKOUT ORDERS ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to load checkout orders."
        }), 500

 # =========================================================
# CHECKOUT
# =========================================================

@app.route(
    "/checkout/<int:post_id>",
    methods=["GET", "POST"]
)
def checkout(post_id):

    # =========================================
    # LOGIN REQUIRED
    # =========================================

    if not session.get("user_logged_in"):

        flash(
            "Please log in before checking out.",
            "error"
        )

        return redirect(
            url_for(
                "login_user",
                next=request.full_path
            )
        )


    # =========================================
    # GET POST
    # =========================================

    try:

        post_response = (
            supabase
            .table("posts")
            .select("*")
            .eq("id", post_id)
            .execute()
        )

        if not post_response.data:

            return "Product not found.", 404

        post = post_response.data[0]


        # =========================================
        # ONLY SPARE PART / ACCESSORY
        # =========================================

        category_raw = (
            post.get("category")
            or ""
        ).strip().lower()

        if category_raw  in (
            "accessorie",
            "accessory",
            "accessories"
        ):
             category = "accessorie"

        elif category_raw in (
            "spare_part",
            "spare parts",
            "sparepart",
            "spareparts"
        ):
            
            category = "spare_part"

        else:
            category = category_raw

        if category not in ("spare_part", "accessorie"):
            print("CHECKOUT REJECTED CATEGORY:", repr(post.get("category")))

            flash(
                "This product is not available through Buy Now.",
                "error"
            )

            return redirect(
                url_for(
                    "home"
                )
            )


        # =========================================
        # GET SELLER PROFILE
        # =========================================

        seller_id = post.get("user_id")

        seller = {}

        if seller_id:

            seller_response = (
                supabase
                .table("profiles")
                .select(
                    "id,full_name,email,"
                    "account_type,business_name,"
                    "business_phone,business_location,"
                    "business_town"
                )
                .eq("id", seller_id)
                .limit(1)
                .execute()
            )

            if seller_response.data:

                seller = seller_response.data[0]


        post["business_name"] = (
            seller.get("business_name")
            or seller.get("full_name")
            or "MOTTECK Seller"
        )

        post["business_phone"] = seller.get(
            "business_phone"
        )

        post["business_location"] = seller.get(
            "business_location"
        )

        post["business_town"] = seller.get(
            "business_town"
        )


        # =========================================
        # DISPLAY CHECKOUT
        # =========================================

        if request.method == "GET":

            return render_template(
                "checkout.html",
                post=post
            )


        # =========================================
        # CREATE ORDER
        # =========================================

        customer_id = session.get("user_id")

        customer_name = (
            request.form.get("customer_name")
            or session.get("full_name")
            or ""
        ).strip()

        customer_email = (
            request.form.get("customer_email")
            or session.get("email")
            or ""
        ).strip()

        customer_phone = (
            request.form.get("customer_phone")
            or ""
        ).strip()

        quantity_raw = (
            request.form.get("quantity")
            or "1"
        ).strip()


        # =========================================
        # VALIDATE QUANTITY
        # =========================================

        try:

            quantity = int(quantity_raw)

            if quantity < 1:
                raise ValueError

        except (ValueError, TypeError):

            flash(
                "Please enter a valid quantity.",
                "error"
            )

            return redirect(
                url_for(
                    "checkout",
                    post_id=post_id
                )
            )


        # =========================================
        # PRICE
        # =========================================

        try:

            unit_price = float(
                post.get("price") or 0
            )

        except (ValueError, TypeError):

            unit_price = 0


        if unit_price <= 0:

            flash(
                "This product does not have a valid price.",
                "error"
            )

            return redirect(
                url_for(
                    "checkout",
                    post_id=post_id
                )
            )


        total_amount = unit_price * quantity

        # =========================================
        # PAYMENT AND FULFILMENT METHOD
        # =========================================

        payment_method = (
            request.form.get("payment_method") or ""
        ).strip().lower()

        if payment_method == "cash_on_delivery":
            
            fulfilment_method = "delivery"

        elif payment_method == "pay_at_business":
            
            fulfilment_method = "pickup"

        else:
            
            flash(
                "Please select an available payment method.",
                "error"
            )

            return redirect(
                url_for("checkout", post_id=post_id)
            )
        
        # =========================================
        # COMMON CUSTOMER / DELIVERY DETAILS
        # =========================================

        delivery_town = (
            request.form.get("delivery_town")
            or ""
        ).strip()

        delivery_area = (
            request.form.get("delivery_area")
            or ""
        ).strip()

        delivery_address = (
            request.form.get("delivery_address")
            or ""
        ).strip()


        # =========================================
        # PRODUCT-SPECIFIC INFORMATION
        # =========================================

        product_name = post.get(
            "product_name"
        ) or post.get(
            "title"
        )


        # -----------------------------------------
        # SPARE PART
        # -----------------------------------------

        if category == "spare_part":

            product_type = "spare_part"

            part_name = (
                request.form.get("part_name")
                or product_name
                or ""
            ).strip()

            part_number = (
                request.form.get("part_number")
                or post.get("part_number")
                or ""
            ).strip()

            vehicle_make = (
                request.form.get("vehicle_make")
                or ""
            ).strip()

            vehicle_model = (
                request.form.get("vehicle_model")
                or ""
            ).strip()

            vehicle_year = (
                request.form.get("vehicle_year")
                or ""
            ).strip()

            engine = (
                request.form.get("engine")
                or ""
            ).strip()

            specifications = (
                request.form.get("specifications")
                or ""
            ).strip()

            variant = None

            brand = (
                post.get("brand")
                or ""
            )


        # -----------------------------------------
        # ACCESSORY
        # -----------------------------------------

        else:

            product_type = "accessory"

            part_name = (
                request.form.get("accessory_name")
                or product_name
                or ""
            ).strip()

            part_number = None

            vehicle_make = (
                request.form.get("vehicle_make")
                or ""
            ).strip()

            vehicle_model = (
                request.form.get("vehicle_model")
                or ""
            ).strip()

            vehicle_year = (
                request.form.get("vehicle_year")
                or ""
            ).strip()

            engine = None

            variant = (
                request.form.get("variant")
                or ""
            ).strip()

            brand = (
                request.form.get("accessory_brand")
                or post.get("brand")
                or ""
            ).strip()

            specifications = (
                request.form.get("specifications")
                or ""
            ).strip()


        # =========================================
        # ORDER NUMBER
        # =========================================

        order_number = (
            "MTK-"
            + datetime.utcnow().strftime("%Y%m%d")
            + "-"
            + uuid.uuid4().hex[:8].upper()
        )


        # =========================================
        # ORDER DATA
        #
        # PAYMENT REMAINS PENDING.
        # =========================================

        order_data = {

            "order_number": order_number,

            "post_id": post_id,

            "customer_id": customer_id,

            "seller_id": seller_id,

            "product_type": product_type,

            "product_name": part_name,

            "quantity": quantity,

            "unit_price": unit_price,

            "total_amount": total_amount,

            "part_number": part_number,

            "brand": brand,

            "vehicle_make": vehicle_make,

            "vehicle_model": vehicle_model,

            "vehicle_year": vehicle_year,

            "engine": engine,

            "variant": variant,

            "specifications": specifications,

            "customer_name": customer_name,

            "customer_email": customer_email,

            "customer_phone": customer_phone,

            "delivery_town": delivery_town,

            "delivery_area": delivery_area,

            "delivery_address": delivery_address,

            "payment_method": payment_method,

            "fulfilment_method": fulfilment_method,

            "payment_status": "unpaid",

            "order_status": "new"

        }


        # =========================================
        # SAVE ORDER
        # =========================================

        order_response = (
            supabase
            .table("orders")
            .insert(order_data)
            .execute()
        )


        if not order_response.data:

            flash(
                "Unable to create your order. Please try again.",
                "error"
            )

            return redirect(
                url_for(
                    "checkout",
                    post_id=post_id
                )
            )


        order = order_response.data[0]


        # =========================================
        # PAYMENT RECORD
        #
        # NOT PAID YET
        # =========================================

        payment_data = {

            "order_id": order.get("id"),

            "amount": total_amount,

            "payment_method": payment_method,

            "payment_status": "unpaid",

            "payment_reference": None

        }


        try:

            supabase.table(
                "payments"
            ).insert(
                payment_data
            ).execute()

        except Exception as payment_error:

            print(
                "PAYMENT RECORD ERROR:",
                repr(payment_error)
            )


        # =========================================
        # ORDER SUCCESS
        # =========================================

        flash(
            "Your order has been placed successfully. "
            "The business will review your order.",
            "success"
        )

        return redirect(
            url_for("dashboard")
        )

    except Exception as e:

        print(
            "CHECKOUT ERROR:",
            repr(e)
        )

        flash(
            "Unable to process checkout. Please try again.",
            "error"
        )

        return redirect(
            url_for(
                "checkout",
                post_id=post_id
            )
        )

# =========================================================
# ORDER PAYMENT
# =========================================================

@app.route(
    "/order/<order_number>/payment"
)
def order_payment(order_number):

    if not session.get("user_logged_in"):

        flash(
            "Please log in to continue.",
            "error"
        )

        return redirect(
            url_for("login_user")
        )


    try:

        response = (
            supabase
            .table("orders")
            .select("*")
            .eq(
                "order_number",
                order_number
            )
            .limit(1)
            .execute()
        )


        if not response.data:

            return "Order not found.", 404


        order = response.data[0]


        # =========================================
        # SECURITY
        # =========================================

        if str(
            order.get("customer_id")
        ) != str(
            session.get("user_id")
        ):

            return "Unauthorized.", 403


        # =========================================
        # ALREADY PAID
        # =========================================

        if order.get("payment_status") == "paid":

            if order.get("invoice_number"):

                return redirect(
                    url_for(
                        "invoice",
                        invoice_number=order.get(
                            "invoice_number"
                        )
                    )
                )


        return render_template(
            "checkout.html",
            post={
                "id": order.get("post_id"),
                "title": order.get("product_name"),
                "price": order.get("unit_price"),
                "category": (
                    "spare_part"
                    if order.get("product_type") == "spare_part"
                    else "accessorie"
                ),
                "product_name": order.get(
                    "product_name"
                ),
                "part_number": order.get(
                    "part_number"
                ),
                "brand": order.get(
                    "brand"
                )
            },
            order=order,
            payment_stage=True
        )


    except Exception as e:

        print(
            "ORDER PAYMENT ERROR:",
            repr(e)
        )

        return "Unable to load payment.", 500
    

# =========================================================
# REQUEST MOTTECK
# =========================================================

@app.route(
    "/request-motteck/<int:post_id>",
    methods=["GET", "POST"]
)
def request_motteck(post_id):

    try:

        # =========================================
        # GET POST
        # =========================================

        post_response = (
            supabase
            .table("posts")
            .select("*")
            .eq("id", post_id)
            .limit(1)
            .execute()
        )

        if not post_response.data:
            return "Post not found.", 404

        post = post_response.data[0]


        # =========================================
        # CUSTOMER SESSION
        # =========================================

        logged_in = bool(
            session.get("user_logged_in")
        )

        customer_id = (
            session.get("user_id")
            if logged_in else None
        )

        seller_id = post.get("user_id")


        # =========================================
        # PREVENT SELF REQUEST
        # =========================================

        if (
            logged_in
            and seller_id
            and customer_id
            and str(seller_id) == str(customer_id)
        ):

            flash(
                "You cannot request MOTTECK through your own listing.",
                "error"
            )

            return redirect(
                url_for("single_post", post_id=post_id)
            )


        # =========================================
        # DISPLAY FORM
        # =========================================

        if request.method == "GET":

            return render_template(
                "request_motteck.html",
                post=post
            )


        # =========================================
        # SERVER-SIDE ANTI-SPAM
        # =========================================

        # Honeypot: genuine customers should leave it empty.

        if request.form.get("website", "").strip():

            return "Request could not be processed.", 400


        # Reject submissions made too quickly.

        try:
            form_started_at = int(
                request.form.get("form_started_at", "0")
            )
        except (ValueError, TypeError):
            form_started_at = 0

        current_time_ms = int(
            datetime.utcnow().timestamp() * 1000
        )

        elapsed = current_time_ms - form_started_at

        if elapsed < 2500 or elapsed > 7200000:

            flash(
                "Please refresh the form and try again.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        # =========================================
        # FORM DATA
        # =========================================

        customer_name = (
            request.form.get("customer_name")
            or session.get("full_name")
            or ""
        ).strip()

        customer_email = (
            request.form.get("customer_email")
            or session.get("email")
            or ""
        ).strip()

        customer_phone = (
            request.form.get("customer_phone")
            or ""
        ).strip()

        town = (
            request.form.get("town")
            or ""
        ).strip()

        request_details = (
            request.form.get("request_details")
            or ""
        ).strip()

        preferred_location = (
            request.form.get("preferred_location")
            or ""
        ).strip()


        # =========================================
        # VALIDATION
        # =========================================

        if not customer_name or len(customer_name) > 100:

            flash(
                "Please enter a valid full name.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        # Kenyan phone number validation.

        phone_clean = customer_phone.replace(
            " ", ""
        ).replace("-", "").replace("(", "").replace(")", "")

        if not re.fullmatch(
            r"(?:\+?254|0)(?:7|1)\d{8}",
            phone_clean
        ):

            flash(
                "Please enter a valid Kenyan phone number.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        if customer_email:

            if (
                len(customer_email) > 150
                or not re.fullmatch(
                    r"[^@\s]+@[^@\s]+\.[^@\s]+",
                    customer_email
                )
            ):

                flash(
                    "Please enter a valid email address.",
                    "error"
                )

                return redirect(
                    url_for("request_motteck", post_id=post_id)
                )


        if not town or len(town) > 100:

            flash(
                "Please enter your town or city.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        if (
            len(request_details) < 15
            or len(request_details) > 3000
        ):

            flash(
                "Please provide more details about your request.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        if len(preferred_location) > 150:

            flash(
                "Preferred location is too long.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        # Require customer agreement.

        if request.form.get("agree_terms") != "yes":

            flash(
                "Please confirm your request information before submitting.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )


        # =========================================
        # CREATE REQUEST NUMBER
        # =========================================

        request_number = (
            "REQ-"
            + datetime.utcnow().strftime("%Y%m%d")
            + "-"
            + uuid.uuid4().hex[:8].upper()
        )


        # =========================================
        # CREATE MOTTECK REQUEST
        #
        # Payment is disabled before launch.
        # No search should begin until payment
        # has been enabled and verified.
        # =========================================

        request_data = {

            "request_number": request_number,

            "post_id": post_id,

            "customer_id": customer_id,

            "seller_id": seller_id,

            "customer_name": customer_name,

            "customer_email": customer_email,

            "customer_phone": phone_clean,

            "town": town,

            "request_details": request_details,

            "preferred_location": preferred_location,

            "status": "new",

            "search_fee_kes": 500,

            "payment_status": "disabled",

            "payment_method": None

        }


        response = (
            supabase
            .table("motteck_requests")
            .insert(request_data)
            .execute()
        )


        if not response.data:

            flash(
                "Unable to save your request. Please try again.",
                "error"
            )

            return redirect(
                url_for("request_motteck", post_id=post_id)
            )

        
        # =========================================
        # SUCCESS
        # =========================================

        flash(
            "Your MOTTECK request has been recorded successfully. "
            "The KES 500 payment service is not yet active. "
            "Your search will begin once payment is enabled and verified.",
            "success"
        )

        return redirect(
            url_for(
                "single_post",
                post_id=post_id
            )
        )


    except Exception as e:

        print(
            "REQUEST MOTTECK ERROR:",
            repr(e)
        )

        flash(
            "Unable to send your request. Please try again.",
            "error"
        )

        return redirect(
            url_for(
                "single_post",
                post_id=post_id
            )
        )

# =========================================================
# MOTTECK REQUEST ADMIN API
# =========================================================

@app.route("/admin/motteck-requests", methods=["GET"])
def admin_motteck_requests():

    # Admin authentication
    if not session.get("logged_in"):
        return jsonify({"error": "Unauthorized"}), 401

    try:

        response = (
            supabase
            .table("motteck_requests")
            .select("*")
            .order("created_at", desc=True)
            .limit(500)
            .execute()
        )

        requests_data = response.data or []

        # Retrieve listing titles from posts table
        post_ids = list({
            r.get("post_id")
            for r in requests_data
            if r.get("post_id") is not None
        })

        posts_by_id = {}

        if post_ids:

            posts_response = (
                supabase
                .table("posts")
                .select("id,title,image_url")
                .in_("id", post_ids)
                .execute()
            )

            posts_by_id = {
                str(p["id"]): p
                for p in (posts_response.data or [])
            }

        # Attach listing information to each request
        for item in requests_data:

            post = posts_by_id.get(
                str(item.get("post_id")),
                {}
            )

            item["post_title"] = post.get(
                "title", "Listing unavailable"
            )

            item["post_image"] = post.get("image_url")

        summary = {
            "total": len(requests_data),
            "new": sum(
                1 for r in requests_data
                if r.get("status") == "new"
            ),
            "in_progress": sum(
                1 for r in requests_data
                if r.get("status") == "in_progress"
            ),
            "completed": sum(
                1 for r in requests_data
                if r.get("status") == "completed"
            ),
            "awaiting_payment": sum(
                1 for r in requests_data
                if r.get("payment_status") in (
                    "pending",
                    "awaiting_payment"
                )
            )
        }

        return jsonify({
            "requests": requests_data,
            "summary": summary
        })

    except Exception as e:

        print(
            "ADMIN MOTTECK REQUESTS ERROR:",
            repr(e)
        )

        return jsonify({
            "error": "Unable to load MOTTECK requests."
        }), 500


# =========================================================
# UPDATE MOTTECK REQUEST STATUS
# =========================================================

@app.route(
    "/admin/motteck-request-status",
    methods=["POST"]
)
def admin_update_motteck_request_status():

    if not session.get("logged_in"):
        return jsonify({"error": "Unauthorized"}), 401

    try:

        data = request.get_json(silent=True) or {}

        request_number = (
            data.get("request_number") or ""
        ).strip()

        new_status = (
            data.get("status") or ""
        ).strip()

        allowed_statuses = {
            "new",
            "in_progress",
            "completed"
        }

        if not request_number:
            return jsonify({
                "error": "Request number is required."
            }), 400

        if new_status not in allowed_statuses:
            return jsonify({
                "error": "Invalid request status."
            }), 400

        response = (
            supabase
            .table("motteck_requests")
            .update({
                "status": new_status
            })
            .eq(
                "request_number",
                request_number
            )
            .execute()
        )

        if not response.data:
            return jsonify({
                "error": "Request not found or update failed."
            }), 404

        return jsonify({
            "success": True,
            "status": new_status
        })

    except Exception as e:

        print(
            "MOTTECK STATUS UPDATE ERROR:",
            repr(e)
        )

        return jsonify({
            "error": "Unable to update request."
        }), 500


# =========================================================
# CUSTOMER INVOICE
# =========================================================

@app.route(
    "/invoice/<invoice_number>"
)
def invoice(invoice_number):

    if not session.get("user_logged_in"):

        flash(
            "Please log in to view your invoice.",
            "error"
        )

        return redirect(
            url_for("login_user")
        )


    try:

        # =========================================
        # GET INVOICE
        # =========================================

        invoice_response = (
            supabase
            .table("invoices")
            .select("*")
            .eq(
                "invoice_number",
                invoice_number
            )
            .limit(1)
            .execute()
        )


        if not invoice_response.data:

            return "Invoice not found.", 404


        invoice_data = invoice_response.data[0]


        # =========================================
        # ONLY PAID INVOICES
        # =========================================

        if invoice_data.get(
            "payment_status"
        ) != "paid":

            return (
                "This invoice has not been paid.",
                403
            )


        customer_id = invoice_data.get(
            "customer_id"
        )

        seller_id = invoice_data.get(
            "seller_id"
        )

        logged_user = session.get(
            "user_id"
        )

        is_admin = session.get(
            "logged_in"
        )


        # =========================================
        # SECURITY
        #
        # Customer, seller or admin only.
        # =========================================

        if not is_admin:

            if (
                str(logged_user)
                != str(customer_id)
                and
                str(logged_user)
                != str(seller_id)
            ):

                return "Unauthorized.", 403


        # =========================================
        # GET ORDER
        # =========================================

        order_id = invoice_data.get(
            "order_id"
        )


        order_response = (
            supabase
            .table("orders")
            .select("*")
            .eq(
                "id",
                order_id
            )
            .limit(1)
            .execute()
        )


        if not order_response.data:

            return "Order not found.", 404


        order = order_response.data[0]


        # =========================================
        # GET PAYMENT
        # =========================================

        payment_response = (
            supabase
            .table("payments")
            .select("*")
            .eq(
                "order_id",
                order_id
            )
            .eq(
                "payment_status",
                "paid"
            )
            .order(
                "created_at",
                desc=True
            )
            .limit(1)
            .execute()
        )


        payment = (
            payment_response.data[0]
            if payment_response.data
            else {}
        )


        # =========================================
        # GET BUSINESS
        # =========================================

        seller_id = order.get(
            "seller_id"
        )

        business = {}


        if seller_id:

            business_response = (
                supabase
                .table("profiles")
                .select(
                    "id,full_name,email,"
                    "business_name,business_phone,"
                    "business_location,business_town"
                )
                .eq(
                    "id",
                    seller_id
                )
                .limit(1)
                .execute()
            )


            if business_response.data:

                business = (
                    business_response.data[0]
                )


        invoice_data["business_name"] = (
            business.get("business_name")
            or business.get("full_name")
            or "Seller"
        )

        invoice_data["business_phone"] = (
            business.get("business_phone")
        )

        invoice_data["business_location"] = (
            business.get("business_location")
        )


        return render_template(
            "invoice.html",
            invoice=invoice_data,
            order=order,
            payment=payment
        )


    except Exception as e:

        print(
            "INVOICE ERROR:",
            repr(e)
        )

        return "Unable to load invoice.", 500

# =========================================================
# ADMIN - ORDERS
# =========================================================

@app.route("/admin/orders")
def admin_orders():

    if not session.get("logged_in"):

        return jsonify({
            "error": "Unauthorized"
        }), 403


    try:

        response = (
            supabase
            .table("orders")
            .select("*")
            .order(
                "created_at",
                desc=True
            )
            .execute()
        )


        orders = response.data or []


        # =========================================
        # ENRICH ORDERS
        # =========================================

        for order in orders:

            # -------------------------------------
            # POST
            # -------------------------------------

            post_id = order.get(
                "post_id"
            )

            if post_id:

                try:

                    post_response = (
                        supabase
                        .table("posts")
                        .select(
                            "id,title,category"
                        )
                        .eq(
                            "id",
                            post_id
                        )
                        .limit(1)
                        .execute()
                    )

                    post = (
                        post_response.data[0]
                        if post_response.data
                        else {}
                    )

                    order["post_title"] = (
                        post.get("title")
                        or order.get("product_name")
                        or "Unknown"
                    )

                    order["category"] = (
                        post.get("category")
                        or order.get("product_type")
                    )

                except Exception:

                    order["post_title"] = (
                        order.get("product_name")
                        or "Unknown"
                    )

            else:

                order["post_title"] = (
                    order.get("product_name")
                    or "Unknown"
                )


            # -------------------------------------
            # CUSTOMER
            # -------------------------------------

            customer_id = order.get(
                "customer_id"
            )

            if customer_id:

                try:

                    customer_response = (
                        supabase
                        .table("profiles")
                        .select(
                            "id,full_name,email"
                        )
                        .eq(
                            "id",
                            customer_id
                        )
                        .limit(1)
                        .execute()
                    )

                    customer = (
                        customer_response.data[0]
                        if customer_response.data
                        else {}
                    )

                    order["customer_profile_name"] = (
                        customer.get("full_name")
                        or order.get("customer_name")
                    )

                    order["customer_profile_email"] = (
                        customer.get("email")
                        or order.get("customer_email")
                    )

                except Exception:

                    order["customer_profile_name"] = (
                        order.get("customer_name")
                    )

                    order["customer_profile_email"] = (
                        order.get("customer_email")
                    )


            # -------------------------------------
            # SELLER
            # -------------------------------------

            seller_id = order.get(
                "seller_id"
            )

            if seller_id:

                try:

                    seller_response = (
                        supabase
                        .table("profiles")
                        .select(
                            "id,full_name,email,"
                            "business_name"
                        )
                        .eq(
                            "id",
                            seller_id
                        )
                        .limit(1)
                        .execute()
                    )

                    seller = (
                        seller_response.data[0]
                        if seller_response.data
                        else {}
                    )

                    order["seller_name"] = (
                        seller.get("business_name")
                        or seller.get("full_name")
                        or "Unknown seller"
                    )

                    order["seller_email"] = (
                        seller.get("email")
                        or ""
                    )

                except Exception:

                    order["seller_name"] = (
                        "Unknown seller"
                    )

                    order["seller_email"] = ""

            else:

                order["seller_name"] = (
                    "Unknown seller"
                )

                order["seller_email"] = ""


        return jsonify({
            "success": True,
            "orders": orders
        })


    except Exception as e:

        print(
            "ADMIN ORDERS ERROR:",
            repr(e)
        )

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# =========================================================
# MOTTECK ADMIN - LOAD INVOICES
# =========================================================

@app.route("/admin/invoices", methods=["GET"])
def admin_invoices():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 401

    try:

        response = (
            supabase
            .table("invoices")
            .select("*")
            .order("created_at", desc=True)
            .limit(1000)
            .execute()
        )

        invoices = response.data or []

        return jsonify({
            "success": True,
            "invoices": invoices
        })

    except Exception as e:

        print("ADMIN INVOICES ERROR:", repr(e))

        return jsonify({
            "success": False,
            "error": "Unable to load invoices."
        }), 500
        
# =========================================================
# ADMIN - ACTIVATE MOTTECK REQUEST PAYMENT
# This automatically creates the invoice through Supabase
# =========================================================

@app.route(
    "/admin/motteck-request-enable-payment",
    methods=["POST"]
)
def admin_enable_motteck_request_payment():

    if not session.get("logged_in"):
        return jsonify({
            "success": False,
            "error": "Unauthorized"
        }), 401

    try:

        data = request.get_json(silent=True) or {}

        request_number = (
            data.get("request_number") or ""
        ).strip()

        if not request_number:
            return jsonify({
                "success": False,
                "error": "Missing request number."
            }), 400

        existing = (
            supabase
            .table("motteck_requests")
            .select("*")
            .eq("request_number", request_number)
            .limit(1)
            .execute()
        )

        if not existing.data:
            return jsonify({
                "success": False,
                "error": "Request not found."
            }), 404

        motteck_request = existing.data[0]

        if motteck_request.get("payment_status") == "paid":
            return jsonify({
                "success": False,
                "error": "This request is already paid."
            }), 400

        if motteck_request.get("payment_status") == "disabled":

            updated = (
                supabase
                .table("motteck_requests")
                .update({
                    "payment_status": "awaiting_payment"
                })
                .eq("request_number", request_number)
                .execute()
            )

            if not updated.data:
                raise Exception(
                    "The request payment status was not updated."
                )

        return jsonify({
            "success": True,
            "message": "Payment activated. Invoice created.",
            "request_number": request_number
        })

    except Exception as e:

        print(
            "ACTIVATE MOTTECK REQUEST PAYMENT ERROR:",
            repr(e)
        )

        return jsonify({
            "success": False,
            "error": "Unable to activate request payment."
        }), 500


# ================= CONTACT =================

@app.route('/contact', methods=['GET', 'POST'])
def contact():

    if request.method == "POST":

        firstname = request.form.get("firstname", "").strip()
        lastname = request.form.get("lastname", "").strip()
        email = request.form.get("email", "").strip()
        inquiry_type = request.form.get("inquiry_type", "").strip()
        message = request.form.get("text", "").strip()

        # ================= VALIDATION =================

        if not all([
            firstname,
            lastname,
            email,
            inquiry_type,
            message
        ]):
            return jsonify({
                "status": "error",
                "message": "Please fill all required fields."
            }), 400

        # ================= RECAPTCHA VERIFICATION =================

        recaptcha_token = request.form.get(
            "g-recaptcha-response", ""
        ).strip()

        if not recaptcha_token:

            return jsonify({
                "status": "error",
                "message": "Please complete the reCAPTCHA verification."
            }), 400

        if not verify_recaptcha(recaptcha_token):

            return jsonify({
                "status": "error",
                "message": "reCAPTCHA verification failed. Please try again."
            }), 400

        # ================= EMAIL CONTENT SECURITY =================

        from html import escape

        safe_firstname = escape(firstname)
        safe_lastname = escape(lastname)
        safe_email = escape(email)
        safe_inquiry_type = escape(inquiry_type)
        safe_message = escape(message)

        try:

            # ================= SEND EMAIL =================

            resend.Emails.send({

                "from": "contact@mottecknetwork.com",

                "to": "mottecknetwork@gmail.com",

                "subject": (
                    f"MOTTECK Contact - {inquiry_type} - "
                    f"{firstname} {lastname}"
                ),

                "reply_to": email,

                "html": f"""
                    <div style="
                        font-family: Arial, sans-serif;
                        max-width: 650px;
                        margin: auto;
                        color: #222;
                    ">

                        <h2 style="
                            background: #111;
                            color: white;
                            padding: 18px;
                            margin: 0;
                        ">
                            New MOTTECK Contact Message
                        </h2>

                        <div style="padding: 20px;">

                            <p>
                                <strong>Inquiry Type:</strong>
                                {safe_inquiry_type}
                            </p>

                            <p>
                                <strong>Name:</strong>
                                {safe_firstname} {safe_lastname}
                            </p>

                            <p>
                                <strong>Email:</strong>
                                {safe_email}
                            </p>

                            <hr>

                            <p>
                                <strong>Message:</strong>
                            </p>

                            <p style="
                                white-space: pre-line;
                                line-height: 1.6;
                            ">
                                {safe_message}
                            </p>

                        </div>

                    </div>
                """
            })

            return jsonify({
                "status": "success",
                "message": "Message sent successfully"
            })

        except Exception as e:

            print("CONTACT ERROR:", str(e))

            return jsonify({
                "status": "error",
                "message": "Failed to send message"
            }), 500

    return render_template(
        "contact.html",
        RECAPTCHA_SITE_KEY=RECAPTCHA_SITE_KEY
    )


# ================= RUN =================
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)