from flask import Flask, jsonify
import os
import json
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

"""
Get today's videos
"""
@app.route("/api/videos/today", methods=["GET"])
def get_videos_today():

    # Path:
    data_file_path = os.path.join("DB", "videos.json")
    
    if not os.path.exists(data_file_path):
        return jsonify({"error": "No data available for today."}), 404
    
    with open(data_file_path, "r", encoding="utf-8") as f:
        videos_list = json.load(f)  # This will be a list of dictionaries

    print("fetch daily videos")
    app.logger.info("Fetched daily videos")
    
    # Wrap a dict
    return jsonify({"videos": videos_list})

"""
Get archive videos
"""
@app.route("/api/videos/archive", methods=["GET"])
def get_videos_archive():

    # Path:
    data_file_path = os.path.join("DB", "old_videos.json")
    
    if not os.path.exists(data_file_path):
        return jsonify({"error": "No archive data available."}), 404
    
    with open(data_file_path, "r", encoding="utf-8") as f:
        videos_list = json.load(f)  # This will be a list of dictionaries

    print("fetch archive vids")
    app.logger.info("Fetched archive videos")
    
    # Wrap a dict
    return jsonify({"videos": videos_list})

"""
Get videos published on today's month and day, in any year
"""
@app.route("/api/videos/todaytest", methods=["GET"])
def get_videos_today_test():
    try:
        # 1. Determine today's month and day in UTC
        today = datetime.now(timezone.utc)
        month_day = today.strftime('%m-%d')  # Format: 'MM-DD'

        # Tests:
        # print(type(month_day))
        # print(month_day)
        # month_day = '11-11'


        app.logger.info(f"Fetching videos for month-day: {month_day}")

        # 2. Query MongoDB for the videos of this month and day
        # Each video document has this shape:
        #   _id           the YouTube video id
        #   monthDay      'MM-DD' taken from datePublished, so one value matches any year
        #   datePublished ISO 8601 string: 'YYYY-MM-DDTHH:MM:SSZ'
        #   title, link, description, author, viewCount
        items = list(get_videos_collection().find({"monthDay": month_day}))
        app.logger.info(f"Number of items fetched: {len(items)}")

        # 3. Transform the data to the desired format
        videos = []
        for item in items:
            video = {
                "author": item.get('author', ''),
                "datePublished": item.get('datePublished', ''),
                "description": item.get('description', ''),
                "id": item.get('_id', ''),
                "link": item.get('link', ''),
                "title": item.get('title', ''),
                "viewCount": str(item.get('viewCount', '0'))  # Convert to string as per API spec
            }
            videos.append(video)

        app.logger.info(f"Total videos to return: {len(videos)}")

        # 4. Return the response
        return jsonify({"videos": videos}), 200

    except PyMongoError as e:
        # The driver's message names the cluster hosts, so it is logged but not returned
        app.logger.error(f"MongoDB error: {str(e)}")
        return jsonify({"error": "Database error"}), 500
    except Exception as e:
        app.logger.error(f"Unexpected error: {str(e)}")
        return jsonify({"error": str(e)}), 500


# Test route
@app.route("/")
def index():
    return "Flask service is up."

if __name__ == "__main__":
    # Serve the app using Waitress
    print("serving app")
    serve(app, host="127.0.0.1", port=5050)
