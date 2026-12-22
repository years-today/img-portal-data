from flask import Flask, jsonify
import os
from flask_cors import CORS
from waitress import serve  # Import Waitress

import logging

app = Flask(__name__)
CORS(app)

# ---- logger stuff
# Flask's default handler writes to stderr, which Vercel shows in its runtime logs.
# There is no log file because a hosted function has no lasting disk to keep one on.
app.logger.setLevel(logging.INFO)
app.logger.info('years.today startup')

# ---- MongoDB stuff
from datetime import datetime, timezone
from threading import Lock
from pymongo import MongoClient
from pymongo.errors import PyMongoError

import os
from dotenv import load_dotenv
load_dotenv()

MONGODB_URI = os.getenv('MONGODB_URI')
MONGODB_DB_NAME = 'years_today'
MONGODB_VIDEOS_COLLECTION = 'videos'

# The most videos any route returns in one response
MAX_VIDEOS_PER_RESPONSE = 50

mongo_client = None
mongo_client_lock = Lock()

def get_videos_collection():
    """
    Return the videos collection, creating the MongoDB client on first use.

    The client is created on first use, not at import time, so that a missing
    or broken MONGODB_URI only fails the routes that need the database.
    It is kept at module level so that all requests share one connection pool.
    """
    global mongo_client

    with mongo_client_lock:
        if mongo_client is None:
            if not MONGODB_URI:
                raise RuntimeError('MONGODB_URI is not set')
            mongo_client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)

    return mongo_client[MONGODB_DB_NAME][MONGODB_VIDEOS_COLLECTION]

# ---- helpers
# Each video document in MongoDB has this shape:
#   _id           the YouTube video id
#   monthDay      'MM-DD' taken from datePublished, so one value matches any year
#   datePublished ISO 8601 string: 'YYYY-MM-DDTHH:MM:SSZ'
#   title, link, description, author, viewCount

def get_today_month_day():
    """
    Return today's month and day in UTC, in the 'MM-DD' format of the monthDay field.
    """
    today = datetime.now(timezone.utc)
    return today.strftime('%m-%d')

def to_api_video(item):
    """
    Convert a MongoDB video document to the format the API returns.
    """
    return {
        "author": item.get('author', ''),
        "datePublished": item.get('datePublished', ''),
        "description": item.get('description', ''),
        "id": item.get('_id', ''),
        "link": item.get('link', ''),
        "title": item.get('title', ''),
        "viewCount": str(item.get('viewCount', '0'))  # Convert to string as per API spec
    }

def sample_videos(match_filter, size):
    """
    Return up to `size` distinct videos, picked at random from the videos matching match_filter.
    If fewer than `size` videos match, all of them are returned.
    """
    pipeline = [
        {"$match": match_filter},
        {"$sample": {"size": size}}
    ]

    videos = []
    seen_ids = set()
    for item in get_videos_collection().aggregate(pipeline):
        # $sample can output the same document more than once, so repeats are skipped
        if item['_id'] in seen_ids:
            continue
        seen_ids.add(item['_id'])
        videos.append(to_api_video(item))

    return videos

@app.errorhandler(PyMongoError)
def handle_database_error(error):
    # The driver's message names the cluster hosts, so it is logged but not returned
    app.logger.error(f"MongoDB error: {str(error)}")
    return jsonify({"error": "Database error"}), 500

# ---- routes

"""
Get today's videos: all videos published on today's month and day in any year, up to 50
If there are more than 50, a random 50 of them are returned
"""
@app.route("/api/videos/today", methods=["GET"])
def get_videos_today():
    month_day = get_today_month_day()

    videos = sample_videos({"monthDay": month_day}, MAX_VIDEOS_PER_RESPONSE)
    app.logger.info(f"Fetched {len(videos)} videos for month-day: {month_day}")

    return jsonify({"videos": videos})

"""
Get archive videos: a batch of up to 50 distinct videos picked at random from all videos
"""
@app.route("/api/videos/archive", methods=["GET"])
def get_videos_archive():
    videos = sample_videos({}, MAX_VIDEOS_PER_RESPONSE)
    app.logger.info(f"Fetched {len(videos)} archive videos")

    return jsonify({"videos": videos})

"""
Get a single video published on today's month and day in any year, or 404 if there is none
This route is for testing
"""
@app.route("/api/videos/todaytest", methods=["GET"])
def get_videos_today_test():
    month_day = get_today_month_day()

    item = get_videos_collection().find_one({"monthDay": month_day})

    if item is None:
        app.logger.info(f"No video for month-day: {month_day}")
        return jsonify({"error": "No video available for today."}), 404

    app.logger.info(f"Fetched one video for month-day: {month_day}")

    return jsonify({"videos": [to_api_video(item)]})

"""
Get a single video by its YouTube id, or 404 if it is not in the database
The frontend uses this to show the details of a shared link
Flask matches the fixed paths above first, so "today" and "archive" are never read as ids
"""
@app.route("/api/videos/<video_id>", methods=["GET"])
def get_video_by_id(video_id):
    item = get_videos_collection().find_one({"_id": video_id})

    if item is None:
        app.logger.info("No video for the requested id")
        return jsonify({"error": "Video not found."}), 404

    app.logger.info(f"Fetched one video by id: {item['_id']}")

    return jsonify({"videos": [to_api_video(item)]})


# Test route
@app.route("/")
def index():
    return "Flask service is up."

if __name__ == "__main__":
    # Serve the app using Waitress
    print("serving app")
    serve(app, host="127.0.0.1", port=5050)
