from fastapi import FastAPI
app=FastAPI(title='CortaAI Engine')
@app.get('/health')
def health():return {'status':'ok','engine':'CortaAI'}
