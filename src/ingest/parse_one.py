from docling.document_converter import DocumentConverter

source = "data/raw/1baa0b89fc554c15b465b6a974be0a63b08124bf5d5987d34e0965fbafea4a2e"

converter = DocumentConverter()
result = converter.convert(source)

document = result.document

print("status:", result.status)
print("pages:", len(document.pages))
print(document.export_to_markdown()[:2000])