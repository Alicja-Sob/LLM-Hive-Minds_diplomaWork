# LLM Hive Minds 

The aim of the project is the development of a distributed system
facilitating cooperation between multiple LLM agents and researching its properties and effectiveness.

The project began as a part of a "Team Project" course at Gdańsk University of Technology
and is now further developed for an engineering diploma at that university.

## Technology Stack
* __Python__ - main programming language used for developing our system
* __JSON__ - used for communication with Ollama API and for handling the question bank 
* [__Ollama__](https://ollama.com/) - allows for the usage of local LLMs
  * [__qwen3:8b__](https://ollama.com/library/qwen3)
  * [__qwen3:4b__](https://ollama.com/library/qwen3)

## How to run the app

Set the computer name (for documentation purposes only) and dataset name in the `shared/sharedVariables.py` file

### SingleAgent and non-distributed MultiAgent

Simply run the `main.py` from respective files

### Distributed MultiAgent version

The below applications must be run in the specific order:

1. `CoordinationServer.py` (FastAPI server) (must be up first)
2. `main.py`
  with environment variables `FASTAPI_URL=http://127.0.0.1:8000`
3. `workerApp.py` (worker application, amount depends mostly on how many models can your computers run at once)
  with environment variables: `WORKER_ID=...;FASTAPI_URL=http://127.0.0.1:8000`. It's imperative to set different ID numbers for each worker application

#### Running it on separate computers

1. Change `FASTAPI_URL` to the IP address of the computer running `CoordinationServer.py` (ex. `FASTAPI_URL = "http://192.168.1.100:8000"`)
   (this change must be applied to all running application no matter the pc)
2. Run the rest of the applications in the order specified above