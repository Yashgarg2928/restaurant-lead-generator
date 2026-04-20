# import google.generativeai as genai

# # 1. Replace this with your actual API key
# API_KEY = "AIzaSyCaw_BLD78WWUG0zBx7yz_GteYCaPuh3FU"

# def test_api_key():
#     print("Testing Gemini API Key...")
    
#     # Configure the library with your key
#     genai.configure(api_key=API_KEY)
    
#     try:
#         # Load the free-tier friendly Gemini 1.5 Flash model
#         model = genai.GenerativeModel('gemini-2.0-flash')
        
#         # Send a simple test prompt
#         response = model.generate_content("Please reply with: 'Success! Your API key is working.'")
        
#         # Print the result
#         print("\n✅ CONNECTION SUCCESSFUL!")
#         print(f"🤖 Gemini says: {response.text}")
        
#     except Exception as e:
#         print("\n❌ CONNECTION FAILED!")
#         print("There is an issue with your API key or network.")
#         print(f"Error details: {e}")

# if __name__ == "__main__":
#     test_api_key()



import os
from azure.ai.inference import ChatCompletionsClient
from azure.ai.inference.models import SystemMessage, UserMessage
from azure.core.credentials import AzureKeyCredential
from dotenv import load_dotenv

load_dotenv()
endpoint = "https://models.github.ai/inference"
model = "openai/gpt-5"
# token = os.environ["GITHUB_TOKEN"]
token = os.getenv("GITHUB_TOKEN")

client = ChatCompletionsClient(
    endpoint=endpoint,
    credential=AzureKeyCredential(token),
)

response = client.complete(
    messages=[
        SystemMessage("You are a helpful assistant."),
        UserMessage("What is the capital of France?"),
    ],
    model=model
)

print(response.choices[0].message.content)

