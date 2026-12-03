import logging

import pytesseract

from PIL import (
    Image,
    ImageOps,
    ImageEnhance,
    ImageFilter
)

from config.settings import (
    TESSERACT_CMD,
    OCR_LANGUAGE,
    OCR_CONFIG,
    OCR_RESIZE_FACTOR,
    OCR_CONTRAST_FACTOR,
    OCR_BINARY_THRESHOLD,
    OCR_MIN_CONFIDENCE
)

logger = logging.getLogger(__name__)

# Tesseract executable location
pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


def extract_image_text(image_path: str) -> str:

    image = Image.open(image_path).convert("RGB")

    image = ImageOps.grayscale(image)
    image = image.resize((
        image.width * OCR_RESIZE_FACTOR,
        image.height * OCR_RESIZE_FACTOR
    ))
    image = ImageEnhance.Contrast(image).enhance(OCR_CONTRAST_FACTOR)
    image = image.filter(ImageFilter.MedianFilter())

    image = image.point(
        lambda pixel: 255 if pixel > OCR_BINARY_THRESHOLD else 0
    )

    # Extract text along with confidence scores.
    ocr_data = pytesseract.image_to_data(
        image,
        lang=OCR_LANGUAGE,
        config=OCR_CONFIG,
        output_type=pytesseract.Output.DICT
    )

    extracted_words = []

    for i, word in enumerate(ocr_data["text"]):

        word = word.strip()
        confidence = float(ocr_data["conf"][i])

        if word and confidence > OCR_MIN_CONFIDENCE:
            extracted_words.append(word)

    return " ".join(extracted_words)


def process_image_records(normalised_records: list[dict]) -> list[dict]:
    """
    Extract OCR text from all image records
    and update their normalised records.
    """

    for record in normalised_records:

        if record["content_type"] != "image":
            continue

        metadata = record["metadata"]
        image_path = metadata["image_path"]

        # One unreadable image should not stop the whole document.
        try:
            extracted_text = extract_image_text(image_path)
        except Exception as error:
            logger.warning("OCR failed for image %s: %s", image_path, error)
            record["text"] = ""
            metadata["ocr_status"] = "failed"
            continue

        # Store OCR text in the image record.
        record["text"] = extracted_text

        # Update OCR processing status.
        metadata["ocr_status"] = (
            "completed" if extracted_text else "no_text_found"
        )

    return normalised_records


# --------------------------------------------------------------
# DISABLED FEATURE: image description with the local Moondream
# vision model (requires `pip install ollama` and `import ollama`).
# Kept for future use; uncomment to enable.
# --------------------------------------------------------------

# def generate_image_description(image_path: str) -> str:
#     """
#     Generate a description of an image using the local
#     Moondream vision-language model.

#     Args:
#         image_path: Path to the extracted image.

#     Returns:
#         A text description of the image.
#     """

#     IMAGE_DESCRIPTION_PROMPT = """
#     You are analysing an image extracted from an enterprise document.

#     Your task is to extract useful information from the image
#     for an Enterprise Knowledge Retrieval system.

#     First, identify the image type:
#     - Flowchart
#     - Process diagram
#     - Architecture diagram
#     - Chart or graph
#     - Table
#     - Screenshot
#     - Other

#     For flowcharts and diagrams:
#     1. Read and report the actual text inside each box or shape.
#     2. Describe the steps in their correct order.
#     3. Explain how the steps are connected using arrows.
#     4. Identify decision points and their Yes/No paths, if present.
#     5. Identify the starting and ending points.
#     6. Preserve names, labels, numbers and conditions exactly where readable.

#     For charts:
#     - Extract the title, labels, values, units and trends.

#     For screenshots:
#     - Identify the visible interface elements and their text.

#     Important rules:
#     - Do not repeat the same information.
#     - Do not invent missing text or relationships.
#     - If text is unclear, explicitly say it is unreadable.
#     - Do not make assumptions based only on the image title.

#     Return a clear, structured description with meaningful details.
#     """

#     response = ollama.chat(
#         model="moondream",
#         messages=[
#             {
#                 "role": "user",
#                 "content": IMAGE_DESCRIPTION_PROMPT,
#                 "images": [image_path]
#             }
#         ]
#     )

#     description = response["message"]["content"].strip()

#     if not description:
#         raise ValueError("Moondream returned an empty description.")

#     return description
