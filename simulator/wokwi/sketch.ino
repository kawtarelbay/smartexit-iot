/*
  SmartExit - Maquette Wokwi (Membre 1)
  ESP32 = capteur de la zone A

  - 2 boutons simulent 2 capteurs infrarouges de comptage (entree / sortie)
  - HC-SR04 simule le capteur a ultrasons (occupation)
  - 3 LED = panneau dynamique : une LED par sortie S1, S2, S3
      allumee fixe = available | clignote = congested | eteinte = blocked
  - 1 LED rouge = alerte locale de zone (occupation >= 85 %)

  Publie toutes les 5 s sur MQTT :  smartexit/esi-groupe/zone/A
  Ecoute l'etat des sorties sur  :  smartexit/esi-groupe/exits
      exemple : {"S1":"available","S2":"congested","S3":"blocked"}
*/

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <time.h>

// ---------- CONFIG ----------
const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASS = "";

const char* MQTT_HOST = "broker.hivemq.com";   // broker public : changez le prefixe des topics !
const int   MQTT_PORT = 1883;

const char* ZONE_ID       = "A";
const int   CAPACITY      = 15975; // meme valeur que stadium_graph.json (zone A)
const int   PMR_DECLARED  = 144;   // PMR par zone (hypothese de la fiche technique)
int         count         = 9000;  // effectif initial
const int   PERSONS_PER_PASS = 10; // demo : 1 appui de bouton = 10 personnes qui passent

const char* TOPIC_DATA  = "smartexit/esi-groupe/zone/A";
const char* TOPIC_EXITS = "smartexit/esi-groupe/exits";

const unsigned long PUBLISH_MS = 5000;   // 1 message = 5 s simulees

// ---------- BROCHES ----------
const int PIN_IN    = 15;   // bouton "IR entree"
const int PIN_OUT   = 4;    // bouton "IR sortie"
const int PIN_TRIG  = 5;    // HC-SR04
const int PIN_ECHO  = 18;   // HC-SR04
const int LED_S1    = 25;
const int LED_S2    = 26;
const int LED_S3    = 27;
const int LED_ALERT = 33;

const int exitPins[3] = {LED_S1, LED_S2, LED_S3};
const char* exitKeys[3] = {"S1", "S2", "S3"};
String exitStatus[3] = {"available", "available", "available"};

// ---------- ETAT ----------
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);

int inCount = 0, outCount = 0;      // passages depuis le dernier envoi
bool lastIn = HIGH, lastOut = HIGH;
unsigned long lastPublish = 0;
int lastOccupancyUs = -1;           // occupation estimee par ultrasons (%)

// ---------- OUTILS ----------
String isoNow() {
  struct tm t;
  if (!getLocalTime(&t, 2000)) return "1970-01-01T00:00:00+00:00";
  char buf[32];
  strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%S+00:00", &t);   // heure UTC
  return String(buf);
}

float readDistanceCm() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  long d = pulseIn(PIN_ECHO, HIGH, 30000);
  if (d == 0) return -1;
  return d * 0.0343 / 2;
}

// 400 cm = zone vide (0 %), 20 cm = zone pleine (100 %)
int occupancyFromDistance(float d) {
  if (d < 0) return -1;
  d = constrain(d, 20, 400);
  return (int)((400 - d) * 100 / 380);
}

// ---------- MQTT ----------
void onMessage(char* topic, byte* payload, unsigned int len) {
  Serial.print("RECU sur ");
  Serial.print(topic);
  Serial.print(" : ");
  for (unsigned int i = 0; i < len; i++) Serial.print((char)payload[i]);
  Serial.println();

  StaticJsonDocument<256> doc;
  DeserializationError err = deserializeJson(doc, payload, len);
  if (err) {
    Serial.print("JSON invalide : ");
    Serial.println(err.c_str());
    return;
  }
  for (int i = 0; i < 3; i++) {
    const char* v = doc[exitKeys[i]] | "";
    if (strlen(v) > 0) exitStatus[i] = v;
  }
  Serial.println("Etat des sorties mis a jour");
}

// Test SANS MQTT : tapez dans le moniteur serie, par exemple   S2 congested
void readSerialCommand() {
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  int sp = line.indexOf(' ');
  if (sp < 0) return;
  String key = line.substring(0, sp);
  String val = line.substring(sp + 1);
  key.toUpperCase();
  val.trim();
  val.toLowerCase();
  if (val != "available" && val != "congested" && val != "blocked") {
    Serial.println("Valeur invalide (available / congested / blocked)");
    return;
  }
  for (int i = 0; i < 3; i++) {
    if (key == exitKeys[i]) {
      exitStatus[i] = val;
      Serial.println("Sortie " + key + " = " + val);
    }
  }
}

void connectWifi() {
  Serial.print("Connexion WiFi");
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
  while (WiFi.status() != WL_CONNECTED) {
    delay(300);
    Serial.print(".");
  }
  Serial.println(" OK");
  configTime(0, 0, "pool.ntp.org");   // heure UTC pour le timestamp
}

void connectMqtt() {
  while (!mqtt.connected()) {
    String clientId = "smartexit-zone-" + String(ZONE_ID) + "-" + String(random(0xffff), HEX);
    Serial.print("Connexion MQTT...");
    if (mqtt.connect(clientId.c_str())) {
      Serial.println(" OK");
      bool ok = mqtt.subscribe(TOPIC_EXITS);
      Serial.print("Abonnement a ");
      Serial.print(TOPIC_EXITS);
      Serial.println(ok ? " : OK" : " : ECHEC");
    } else {
      Serial.print(" echec (");
      Serial.print(mqtt.state());
      Serial.println("), nouvel essai dans 2 s");
      delay(2000);
    }
  }
}

void publishZone() {
  // flux reels : on ne depasse jamais la capacite ni 0
  int realIn  = min(inCount, CAPACITY - count);
  int realOut = min(outCount, count + realIn);
  count += realIn - realOut;
  inCount = 0;
  outCount = 0;

  StaticJsonDocument<384> doc;
  doc["timestamp"] = isoNow();
  doc["zone"]      = ZONE_ID;
  doc["count"]     = count;
  doc["pmr_count"] = min(PMR_DECLARED, count);
  doc["in"]        = realIn;
  doc["out"]       = realOut;
  doc["exit_S1"]   = exitStatus[0];
  doc["exit_S2"]   = exitStatus[1];
  doc["exit_S3"]   = exitStatus[2];

  char buffer[384];
  size_t n = serializeJson(doc, buffer);
  mqtt.publish(TOPIC_DATA, (const uint8_t*)buffer, n);

  Serial.print("PUBLIE : ");
  Serial.println(buffer);
  Serial.printf("Occupation (comptage) : %d %% | (ultrasons) : %d %%\n",
                count * 100 / CAPACITY, lastOccupancyUs);
}

// ---------- BOUTONS ----------
void readButtons() {
  bool in = digitalRead(PIN_IN);
  bool out = digitalRead(PIN_OUT);
  if (lastIn == HIGH && in == LOW)   { inCount += PERSONS_PER_PASS;  delay(30); }
  if (lastOut == HIGH && out == LOW) { outCount += PERSONS_PER_PASS; delay(30); }
  lastIn = in;
  lastOut = out;
}

// ---------- LED ----------
void updateLeds() {
  bool blink = (millis() / 300) % 2;
  for (int i = 0; i < 3; i++) {
    if (exitStatus[i] == "available")      digitalWrite(exitPins[i], HIGH);
    else if (exitStatus[i] == "congested") digitalWrite(exitPins[i], blink);
    else                                   digitalWrite(exitPins[i], LOW);   // blocked
  }

  int occCount = (count + inCount - outCount) * 100 / CAPACITY;
  int occ = max(occCount, lastOccupancyUs);
  digitalWrite(LED_ALERT, occ >= 85 ? HIGH : LOW);
}

// ---------- SETUP / LOOP ----------
void setup() {
  Serial.begin(115200);
  pinMode(PIN_IN, INPUT_PULLUP);
  pinMode(PIN_OUT, INPUT_PULLUP);
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  for (int i = 0; i < 3; i++) pinMode(exitPins[i], OUTPUT);
  pinMode(LED_ALERT, OUTPUT);

  connectWifi();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setCallback(onMessage);
  connectMqtt();
  lastPublish = millis();
}

void loop() {
  if (!mqtt.connected()) {
    Serial.print("MQTT deconnecte, etat = ");
    Serial.println(mqtt.state());
    connectMqtt();
  }
  mqtt.loop();
  readSerialCommand();

  readButtons();
  lastOccupancyUs = occupancyFromDistance(readDistanceCm());
  updateLeds();

  if (millis() - lastPublish >= PUBLISH_MS) {
    lastPublish = millis();
    publishZone();
  }
}
