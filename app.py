import streamlit as st
import os
import dotenv
from openai import OpenAI

_ = dotenv.load_dotenv(dotenv.find_dotenv())

client = OpenAI(
    api_key = os.environ.get('OPENROUTER_API_KEY'),
    base_url = "https://openrouter.ai/api/v1"
)


def get_completion(prompt, model="openai/gpt-6-luna"):
    messages = [{"role": "user", "content": prompt}]
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0, # this is the degree of randomness of the model's output
    )
    return response.choices[0].message.content


# Test Connection
model="openai/gpt-6-luna"
prompt = """
Just return "Connection OK (200)"
"""


response = get_completion(prompt=prompt, model=model)
print(response)
