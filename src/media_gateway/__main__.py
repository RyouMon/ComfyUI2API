import uvicorn

if __name__ == "__main__":
    uvicorn.run("media_gateway.main:app", host="0.0.0.0", port=19140, reload=False)

