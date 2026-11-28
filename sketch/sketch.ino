#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <DHT.h>
#include "secrets.h"

//customizable settings.
const int WARMUP_SECONDS = 60;      
const int HOLD_TIME = 10000; 
const int DARK_LEVEL = 2800;    

//pin config
const int PIR1_PIN = 27;
const int PIR2_PIN = 14;
const int LED1_PIN = 25;
const int LED2_PIN = 33;
const int DHT_PIN = 4;
const int LDR_PIN = 35;

//objects/instances
Adafruit_SSD1306 display(128, 64, &Wire, -1);
DHT dht(DHT_PIN, DHT22);
WiFiClientSecure client;
HTTPClient http;

//variables
bool zone1Active = false, zone2Active = false;
unsigned long zone1LastMotion = 0, zone2LastMotion = 0;
bool led1On = false, led2On = false;

float temperature = 0, humidity = 0;
int lightValue = 0;
bool isDark = false;

unsigned long runTime = 0, led1OnTime = 0, led2OnTime = 0;
unsigned long lastLoopTime = 0, lastDhtRead = 0;
unsigned long lastLiveSend = 0, lastHistorySend = 0;
String lastSentState = "";
bool databaseOk = false;

//oled helper function
void showMessage(String line1, String line2) {
  display.clearDisplay();
  display.setCursor(0, 16);
  display.println(line1);
  display.println();
  display.println(line2);
  display.display();
}

//wifi conn
void connectWiFi() {
  showMessage("Connecting to Wi-Fi", WIFI_NAME);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);

  for (int tries = 0; WiFi.status() != WL_CONNECTED && tries < 30; tries++) {
    delay(500);
  }

  showMessage(WiFi.status() == WL_CONNECTED ? "Wi-Fi connected" : "Wi-Fi failed", "");
  delay(1000);
}

//sensors, logic and display stuff
void readSensors() {
  if (millis() - lastDhtRead >= 2500) {
    lastDhtRead = millis();
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) {
      temperature = t;
      humidity = h;
    }
  }
  lightValue = analogRead(LDR_PIN);
  isDark = lightValue > DARK_LEVEL;
}

void updateZonesAndLights() {
  if (digitalRead(PIR1_PIN) == HIGH) {
    zone1Active = true;
    zone1LastMotion = millis();
  } else if (millis() - zone1LastMotion >= HOLD_TIME) {
    zone1Active = false;
  }

  if (digitalRead(PIR2_PIN) == HIGH) {
    zone2Active = true;
    zone2LastMotion = millis();
  } else if (millis() - zone2LastMotion >= HOLD_TIME) {
    zone2Active = false;
  }

  led1On = zone1Active && isDark;
  led2On = zone2Active && isDark;

  digitalWrite(LED1_PIN, led1On);
  digitalWrite(LED2_PIN, led2On);
}

void showScreen() {
  display.clearDisplay();
  display.setCursor(0, 0);
  display.println(String("Z1:") + (zone1Active ? "MOTION" : "idle") + " LED:" + (led1On ? "ON" : "off"));
  display.println(String("Z2:") + (zone2Active ? "MOTION" : "idle") + " LED:" + (led2On ? "ON" : "off"));
  display.println("Temp: " + String(temperature, 1) + " C");
  display.println("Humidity: " + String(humidity, 0) + " %");
  display.println("Light: " + String(lightValue) + (isDark ? " Dark" : " Bright"));
  display.println(databaseOk ? "Cloud: OK" : "Cloud: offline");
  display.display();
}

//firebase
void sendToFirebase(String path, bool addNew) {
  String json = "{";
  json += "\"zone1\":" + String(zone1Active) + ",";
  json += "\"zone2\":" + String(zone2Active) + ",";
  json += "\"light1\":" + String(led1On) + ",";
  json += "\"light2\":" + String(led2On) + ",";
  json += "\"temperature\":" + String(temperature, 1) + ",";
  json += "\"humidity\":" + String(humidity, 1) + ",";
  json += "\"lightLevel\":" + String(lightValue) + ",";
  json += "\"dark\":" + String(isDark) + ",";
  json += "\"runSeconds\":" + String(runTime / 1000) + ",";
  json += "\"light1Seconds\":" + String(led1OnTime / 1000) + ",";
  json += "\"light2Seconds\":" + String(led2OnTime / 1000) + ",";
  json += "\"time\":{\".sv\":\"timestamp\"}";
  json += "}";

  http.begin(client, DATABASE_URL + path + ".json");
  http.addHeader("Content-Type", "application/json");
  int code = addNew ? http.POST(json) : http.PUT(json);
  databaseOk = (code == 200);
  http.end();
}

void uploadData() {
  if (WiFi.status() != WL_CONNECTED) {
    databaseOk = false;
    return;
  }

  String state = String(zone1Active) + String(zone2Active) + String(led1On) + String(led2On);
  bool changed = (state != lastSentState);

  if (changed || millis() - lastLiveSend >= 5000) {
    sendToFirebase("/classroom/live", false);
    lastLiveSend = millis();
  }

  if (changed || millis() - lastHistorySend >= 10000) {
    sendToFirebase("/classroom/history", true);
    lastHistorySend = millis();
  }

  lastSentState = state;
}

//main setup and loop
void setup() {
  Serial.begin(115200);
  pinMode(PIR1_PIN, INPUT);
  pinMode(PIR2_PIN, INPUT);
  pinMode(LED1_PIN, OUTPUT);
  pinMode(LED2_PIN, OUTPUT);

  dht.begin();
  display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);

  connectWiFi();
  client.setInsecure();
  http.setTimeout(3000);

  for (int i = WARMUP_SECONDS; i > 0; i--) {
    showMessage("PIR warming up...", String(i) + " seconds left");
    delay(1000);
  }

  lastLoopTime = millis();
}

void loop() {
  unsigned long now = millis();
  unsigned long passed = now - lastLoopTime;
  lastLoopTime = now;

  runTime += passed;
  if (led1On) led1OnTime += passed;
  if (led2On) led2OnTime += passed;

  readSensors();
  updateZonesAndLights();
  showScreen();
  uploadData();

  delay(100);
}