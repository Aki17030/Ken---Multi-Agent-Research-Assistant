import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse

load_dotenv()

DEFAULT_BEDROCK_MODEL_ID = "apac.amazon.nova-pro-v1:0"
DEFAULT_AWS_REGION = "ap-south-1"


def get_bedrock_config() -> tuple[str, str]:
    """Return the configured (model_id, region_name) for Amazon Bedrock."""
    model_id = os.getenv("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL_ID)
    region_name = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or DEFAULT_AWS_REGION
    return model_id, region_name


@lru_cache(maxsize=1)
def get_llm() -> ChatBedrockConverse:
    """Return a lazily initialized ChatBedrockConverse instance.

    Uses standard AWS credential resolution (AWS_PROFILE locally,
    IAM instance role in App Runner). Never embeds credentials in code.
    """
    model_id, region_name = get_bedrock_config()
    return ChatBedrockConverse(
        model=model_id,
        region_name=region_name,
        temperature=0,
    )
