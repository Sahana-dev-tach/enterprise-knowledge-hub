# from src.image_processing.image_analyser import (
#     generate_image_description
# )

# image_path = (
#     "data/processed/images/Enterprise_Employee_Handbook_2026/"
#     "page_7_image_5.png"
# )

# description = generate_image_description(image_path)

# print("\nGenerated Image Description:")
# print(description)
from pathlib import Path
from PIL import Image
from src.retrieval.retriever import retrieve_chunks

from src.image_processing.image_analyser import process_image_records
from src.chunking.document_chunker import chunk_documents
from src.ingestion.document_extractor import extract_document
from src.ingestion.document_normalizer import normalise_document
from src.embeddings.embedding_generator import generate_embeddings
from src.vector_store.vector_store import store_embeddings

def process_document(file_path: str) -> list:

    # Step 1: Extract document content using the matching extractor.
    extracted_content = extract_document(file_path)

    print("\nDocument extraction completed.")

    # Step 2: Normalise extracted records.
    normalised_records = normalise_document(
        file_path,
        extracted_content,
        access_tags=["internal"]
    )
    print("Access tags:", normalised_records[0]["access_tags"])
    print("\nDocument normalisation completed.")

if __name__ == "__main__":

    file_path = "data/input/Enterprise_Employee_Handbook_2026.pdf"

    normalised_records = process_document(file_path)