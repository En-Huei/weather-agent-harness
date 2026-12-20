from google import genai

client = genai.Client(
    vertexai=True,
    project="gdp-event-ddykpd",
    location="global",
)

for model_name in ["gemini-4-neon", "gemini-3.5-flash"]:
    try:
        response = client.models.generate_content(
            model=model_name,
            contents="用一句繁體中文確認 Vertex AI 連線成功。",
        )
        print(f"[{model_name}] OK -> {response.text}")
    except Exception as e:
        print(f"[{model_name}] Failed -> {e}")