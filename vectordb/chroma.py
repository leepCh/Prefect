import chromadb

client = chromadb.PersistentClient(path='./chroma_data')

collection = client.create_collection("my_docs")

collection = client.get_or_create_collection(name = 'student_knowledge_base')

collection.add(
    documents=["The cat sat on the mat", "Python is a programming language", "Java is also a programming language"],
    ids=["doc1", "doc2","doc3"]
)

results = collection.query(
    query_texts=["Tell me about coding"],
    n_results=2
)

print(results["documents"])
