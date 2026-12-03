/*
 * Wokwi ESP32 Sketch - Monitoreo Hidraulico SIMHEI AUTODEMA 2026 (Arequipa, Peru)
 *
 * Nodo simulado: CHILI-EL-PANE (Represa El Pañe - Sistema Chili, Vol. Util Max 97.18 Hm3)
 * Envia lecturas reales de 2026 via HTTP POST al endpoint serverless /api/v1/telemetry.
 *
 * Instrucciones en Wokwi (https://wokwi.com):
 *  1. Crea un proyecto "ESP32" (Arduino).
 *  2. Copia este sketch en sketch.ino.
 *  3. Reemplaza API_ENDPOINT con tu URL de Cloud Run y IOT_API_KEY con tu clave.
 *  4. Inicia la simulacion y observa el Serial Monitor (115200 baudios).
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>

const char* WIFI_SSID     = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";

// Configurar antes de ejecutar (NUNCA subir claves reales a GitHub)
const char* API_ENDPOINT = "https://YOUR-CLOUD-RUN-SERVICE.run.app/api/v1/telemetry";
const char* IOT_API_KEY  = "REPLACE_WITH_YOUR_IOT_API_KEY";

const unsigned long SEND_INTERVAL_MS = 10000; // 10 segundos

struct DamSample {
  const char* fecha;
  float nivel_embalse_msnm;
  float volumen_util_hm3;
  float caudal_descarga_m3s;
  float precipitacion_mm;
};

// Lecturas reales 2026 de Represa El Pañe (CHILI-EL-PANE, Vol. Util Max 97.18 Hm3)
const DamSample SAMPLES[] = {
  {"2026-01-01", 4533.50f, 36.50f, 0.03f,  5.90f},
  {"2026-01-13", 4533.61f, 37.76f, 0.03f, 24.60f}, // Alerta ADVERTENCIA: precipitacion >= 15 mm
  {"2026-04-01", 4537.10f, 71.20f, 1.50f,  2.10f},
  {"2026-09-15", 4535.20f, 52.40f, 3.20f,  0.00f},
  {"2026-12-03", 4533.80f, 39.40f, 2.80f,  1.20f}
};
const size_t NUM_SAMPLES = sizeof(SAMPLES) / sizeof(SAMPLES[0]);
size_t currentIndex = 0;

void connectWiFi() {
  Serial.print("Conectando a WiFi ");
  Serial.print(WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("WiFi conectado. IP: ");
  Serial.println(WiFi.localIP());
}

String buildPayload(const DamSample& s) {
  float pct = (s.volumen_util_hm3 / 97.18f) * 100.0f;
  String json = "{";
  json += "\"fecha\":\"" + String(s.fecha) + "\",";
  json += "\"sistema\":\"Chili\",";
  json += "\"station_id\":\"CHILI-EL-PANE\",";
  json += "\"estacion\":\"Represa El Pañe\",";
  json += "\"tipo_estacion\":\"represa\",";
  json += "\"vol_util_max_hm3\":97.18,";
  json += "\"nivel_embalse_msnm\":" + String(s.nivel_embalse_msnm, 2) + ",";
  json += "\"volumen_util_hm3\":" + String(s.volumen_util_hm3, 2) + ",";
  json += "\"porcentaje_llenado\":" + String(pct, 2) + ",";
  json += "\"caudal_descarga_m3s\":" + String(s.caudal_descarga_m3s, 2) + ",";
  json += "\"precipitacion_mm\":" + String(s.precipitacion_mm, 2);
  json += "}";
  return json;
}

void sendTelemetry(const DamSample& sample) {
  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
  }

  WiFiClientSecure client;
  client.setInsecure();

  HTTPClient http;
  if (!http.begin(client, API_ENDPOINT)) {
    Serial.println("[ERROR] No se pudo inicializar HTTPClient.");
    return;
  }

  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-KEY", IOT_API_KEY);

  String payload = buildPayload(sample);
  unsigned long startMs = millis();
  int httpCode = http.POST(payload);
  unsigned long latencyMs = millis() - startMs;

  Serial.print("[ESP32 CHILI-EL-PANE] Fecha=");
  Serial.print(sample.fecha);
  Serial.print(" | Vol=");
  Serial.print(sample.volumen_util_hm3, 2);
  Serial.print(" Hm3 | HTTP=");
  Serial.print(httpCode);
  Serial.print(" | Latencia=");
  Serial.print(latencyMs);
  Serial.println(" ms");

  if (httpCode > 0) {
    Serial.println(http.getString());
  } else {
    Serial.println(http.errorToString(httpCode));
  }

  http.end();
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("=== Nodo ESP32 CHILI-EL-PANE | SIMHEI AUTODEMA 2026 ===");
  connectWiFi();
}

void loop() {
  sendTelemetry(SAMPLES[currentIndex]);
  currentIndex = (currentIndex + 1) % NUM_SAMPLES;
  delay(SEND_INTERVAL_MS);
}
