# -*- coding: utf-8 -*-
"""
華通電腦 - 天氣查詢後端伺服器
透過公司代理 (proxy.compeq-cq.com.cn:8080) 轉接 Open-Meteo 天氣 API，
讓區網用戶無需直接連外網即可查詢天氣。

啟動方式：python weather_server.py
網址：http://<本機IP>:8000/weather.html
"""
import http.server
import json
import urllib.request
import urllib.parse
import socketserver
import threading
import datetime

PORT = 8000
PROXY = "http://proxy.compeq-cq.com.cn:8080"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"

WEEKDAYS = ["週日", "週一", "週二", "週三", "週四", "週五", "週六"]

# 台灣常用城市座標（快速對照，避免每次地理編碼）
TAIWAN_CITIES = {
    "台北": [25.03, 121.56], "新北": [25.01, 121.46], "基隆": [25.13, 121.74],
    "桃園": [24.99, 121.30], "新竹": [24.81, 120.97], "苗栗": [24.56, 120.82],
    "台中": [24.14, 120.67], "彰化": [24.08, 120.54], "南投": [23.91, 120.69],
    "雲林": [23.71, 120.43], "嘉義": [23.48, 120.45], "台南": [22.99, 120.21],
    "高雄": [22.62, 120.31], "屏東": [22.55, 120.55], "宜蘭": [24.70, 121.74],
    "花蓮": [23.98, 121.60], "台東": [22.76, 121.15], "澎湖": [23.57, 119.58],
    "金門": [24.44, 118.32], "馬祖": [26.16, 119.95],
    "香港": [22.32, 114.17], "澳門": [22.20, 113.55],
    "上海": [31.23, 121.47], "北京": [39.90, 116.40], "深圳": [22.54, 114.06],
    "廣州": [23.13, 113.26], "東京": [35.68, 139.69], "新加坡": [1.35, 103.82],
}


def fetch_json(url):
    """透過公司代理抓取 JSON"""
    proxy = urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
    opener = urllib.request.build_opener(proxy)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener.open(req, timeout=15) as resp:
        return json.load(resp)


def get_coords(city_name):
    """取得城市座標，先查本地對照，再查地理編碼 API"""
    if city_name in TAIWAN_CITIES:
        return TAIWAN_CITIES[city_name], city_name
    try:
        url = GEOCODING + "?name=" + urllib.parse.quote(city_name) + "&count=1&language=zh&format=json"
        data = fetch_json(url)
        results = data.get("results") or []
        if results:
            r = results[0]
            return [r["latitude"], r["longitude"]], r.get("name", city_name)
    except Exception:
        pass
    return None, city_name


def build_weather(lat, lon, resolved_name):
    url = (OPEN_METEO + "?latitude={}&longitude={}".format(lat, lon) +
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,wind_speed_10m" +
           "&hourly=temperature_2m,weather_code" +
           "&daily=weather_code,temperature_2m_max,temperature_2m_min" +
           "&forecast_days=5&timezone=Asia%2FTaipei")
    data = fetch_json(url)
    cur = data.get("current", {})
    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    daily = data.get("daily", {})

    # 抓未來 12 小時（從下一個整點開始）
    hour_list = []
    idx = 0
    if times:
        now_h = cur.get("time", "")[:13]
        for i, t in enumerate(times):
            if t[:13] > now_h:
                idx = i
                break
        for i in range(idx, min(idx + 12, len(times))):
            hour_list.append({
                "time": times[i][11:16],
                "temp": round(hourly["temperature_2m"][i]),
                "code": hourly["weather_code"][i],
            })

    # 5 日預報
    day_list = []
    d_times = daily.get("time", [])
    for i, d in enumerate(d_times):
        day_list.append({
            "day": d[5:],   # MM-DD
            "week": WEEKDAYS[(datetime.date.fromisoformat(d).weekday() + 1) % 7],
            "code": daily["weather_code"][i],
            "temp_max": round(daily["temperature_2m_max"][i]),
            "temp_min": round(daily["temperature_2m_min"][i]),
        })

    return {
        "temperature": round(cur.get("temperature_2m", 0)),
        "apparent_temperature": round(cur.get("apparent_temperature", 0)),
        "humidity": cur.get("relative_humidity_2m", 0),
        "wind_speed": round(cur.get("wind_speed_10m", 0), 1),
        "weather_code": cur.get("weather_code", 0),
        "is_day": cur.get("is_day", 1),
        "city": resolved_name,
        "city_resolved": resolved_name,
        "hourly": hour_list,
        "daily": day_list,
        "updated": cur.get("time", ""),
    }


class WeatherHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        # 天氣 API
        if parsed.path == "/api/weather":
            query = urllib.parse.parse_qs(parsed.query)
            city = (query.get("city") or ["台北"])[0].strip()
            lat = query.get("lat")
            lon = query.get("lon")

            try:
                if lat and lon:
                    coords, resolved = [float(lat[0]), float(lon[0])], None
                else:
                    coords, resolved = get_coords(city)

                if not coords:
                    self.send_json(404, {"error": "找不到城市：" + city})
                    return

                lat_v, lon_v = coords
                payload = build_weather(lat_v, lon_v, resolved or city)
                if not resolved:
                    payload["city"] = city
                self.send_json(200, payload)
            except Exception as e:
                self.send_json(500, {"error": "伺服器擷取天氣失敗: " + str(e)})
            return

        # 其他靜態檔案（weather.html 等）
        super().do_GET()

    def send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # 簡化記錄格式
        print("[{}] {} {}".format(self.log_date_time_string(), self.address_string(), fmt % args))


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    # 允許被 Ctrl+C 中斷
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), WeatherHandler)
        print("=" * 56)
        print("  天氣查詢伺服器啟動成功")
        print("  本機網址 : http://127.0.0.1:{}/weather.html".format(PORT))
        print("  區網網址 : http://<本機IP>:{}/weather.html".format(PORT))
        print("  按 Ctrl+C 停止")
        print("=" * 56)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器已停止")
