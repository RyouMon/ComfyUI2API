import uvicorn

if __name__ == "__main__":
    uvicorn.run("comfyui2api.main:app", host="0.0.0.0", port=19140, reload=False)
