from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from local_constants import PROJECT_STORAGE_BUCKET

from google.cloud import firestore, storage
from google.oauth2 import id_token
from google.auth.transport import requests

import tempfile
import hashlib
from starlette import status


app = FastAPI()

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

db = firestore.Client()
storage_client = storage.Client()

BUCKET_NAME = PROJECT_STORAGE_BUCKET
bucket = storage_client.bucket(BUCKET_NAME)

firebase_request_adapter = requests.Request()


def validate_firebase_token(token):
    if not token:
        return None

    try:
        user_token = id_token.verify_firebase_token(
            token,
            firebase_request_adapter
        )
        return user_token
    except Exception as error:
        print(error)
        return None


def get_redirect_url(folder_id=None, error=None):
    url = "/dashboard"

    if folder_id:
        url += f"?folder={folder_id}"
        if error:
            url += f"&error={error}"
    elif error:
        url += f"?error={error}"

    return url


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if user_token:
        return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={}
    )


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]
    user_email = user_token.get("email")

    error = request.query_params.get("error")
    current_folder = request.query_params.get("folder") or None

    user_ref = db.collection("users").document(user_id)
    user_doc = user_ref.get()

    if not user_doc.exists:
        user_ref.set({
            "uid": user_id,
            "email": user_email,
            "root_directory": "/"
        })

        db.collection("folders").add({
            "name": "/",
            "parent_id": None,
            "owner": user_id,
            "path": "/",
            "is_root": True
        })
    else:
        user_ref.set({
            "uid": user_id,
            "email": user_email
        }, merge=True)

    folders = []
    for doc in db.collection("folders").where("owner", "==", user_id).stream():
        data = doc.to_dict()
        data["id"] = doc.id

        if (data.get("parent_id") or None) == current_folder:
            folders.append(data)

    files = []
    hash_counts = {}

    for doc in db.collection("files").where("owner", "==", user_id).stream():
        data = doc.to_dict()
        data["id"] = doc.id

        if (data.get("folder_id") or None) == current_folder:
            files.append(data)

            file_hash = data.get("hash")
            if file_hash:
                hash_counts[file_hash] = hash_counts.get(file_hash, 0) + 1

    for file_data in files:
        file_hash = file_data.get("hash")
        file_data["duplicate"] = bool(file_hash and hash_counts.get(file_hash, 0) > 1)

    current_folder_name = ""
    parent_folder = None

    if current_folder:
        folder_doc = db.collection("folders").document(current_folder).get()

        if folder_doc.exists:
            folder_data = folder_doc.to_dict()

            if folder_data.get("owner") != user_id:
                return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

            current_folder_name = folder_data.get("name", "")
            parent_folder = folder_data.get("parent_id") or None

    shared_files = []

    for doc in db.collection("files").stream():
        data = doc.to_dict()

        if user_email in data.get("shared_with", []):
            data["id"] = doc.id
            shared_files.append(data)

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "folders": folders,
            "files": files,
            "error": error,
            "current_folder": current_folder,
            "current_folder_name": current_folder_name,
            "parent_folder": parent_folder,
            "user_email": user_email,
            "shared_files": shared_files,
        }
    )


@app.post("/create-folder")
async def create_folder(request: Request):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    form = await request.form()
    folder_name = form.get("folder_name")
    current_folder = form.get("current_folder") or None

    if folder_name:
        for doc in db.collection("folders").where("owner", "==", user_id).stream():
            data = doc.to_dict()

            if data.get("name") == folder_name and (data.get("parent_id") or None) == current_folder:
                return RedirectResponse(
                    get_redirect_url(current_folder, "exists"),
                    status_code=status.HTTP_302_FOUND
                )
            
        parent_path = "/"

        if current_folder:
            parent_doc = db.collection("folders").document(current_folder).get()

            if parent_doc.exists:
                parent_data = parent_doc.to_dict()
                parent_path = parent_data.get("path", "/")

        folder_path = f"{parent_path}/{folder_name}" if parent_path != "/" else f"/{folder_name}"

        db.collection("folders").add({
            "name": folder_name,
            "parent_id": current_folder,
            "owner": user_id,
            "path": folder_path
        })

    return RedirectResponse(
        get_redirect_url(current_folder),
        status_code=status.HTTP_302_FOUND
    )


@app.get("/delete-folder/{folder_id}")
async def delete_folder(request: Request, folder_id: str):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    folder_ref = db.collection("folders").document(folder_id)
    folder_doc = folder_ref.get()

    if not folder_doc.exists:
        return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

    folder_data = folder_doc.to_dict()

    if folder_data.get("owner") != user_id:
        return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

    parent_folder = folder_data.get("parent_id") or None

    for doc in db.collection("folders").where("owner", "==", user_id).stream():
        data = doc.to_dict()
        if (data.get("parent_id") or None) == folder_id:
            return RedirectResponse(
                get_redirect_url(parent_folder, "folder_not_empty"),
                status_code=status.HTTP_302_FOUND
            )

    for doc in db.collection("files").where("owner", "==", user_id).stream():
        data = doc.to_dict()
        if (data.get("folder_id") or None) == folder_id:
            return RedirectResponse(
                get_redirect_url(parent_folder, "folder_not_empty"),
                status_code=status.HTTP_302_FOUND
            )

    folder_ref.delete()

    return RedirectResponse(
        get_redirect_url(parent_folder),
        status_code=status.HTTP_302_FOUND
    )


@app.post("/upload-file")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    current_folder: str = Form("")
):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]
    current_folder = current_folder or None

    file_name = file.filename
    file_bytes = await file.read()
    file_hash = hashlib.sha256(file_bytes).hexdigest()

    for doc in db.collection("files").where("owner", "==", user_id).stream():
        data = doc.to_dict()

        if data.get("name") == file_name and (data.get("folder_id") or None) == current_folder:
            return templates.TemplateResponse(
                request=request,
                name="overwrite.html",
                context={
                    "current_folder": current_folder
                }
            )

    storage_name = f"{user_id}/{file_hash}_{file_name}"

    blob = bucket.blob(storage_name)
    blob.upload_from_string(file_bytes, content_type=file.content_type)


    folder_path = "/"

    if current_folder:
        folder_doc = db.collection("folders").document(current_folder).get()

        if folder_doc.exists:
            folder_data = folder_doc.to_dict()
            folder_path = folder_data.get("path", "/")

    db.collection("files").add({
        "name": file_name,
        "storage_name": storage_name,
        "folder_id": current_folder,
        "path": f"{folder_path}/{file_name}" if folder_path != "/" else f"/{file_name}",
        "hash": file_hash,
        "owner": user_id,
        "shared_with": []
    })

    return RedirectResponse(
        get_redirect_url(current_folder),
        status_code=status.HTTP_302_FOUND
    )

@app.post("/overwrite-file")
async def overwrite_file(
    request: Request,
    file: UploadFile = File(...),
    current_folder: str = Form("")
):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    current_folder = current_folder or None

    file_name = file.filename
    file_bytes = await file.read()
    file_hash = hashlib.sha256(file_bytes).hexdigest()

    existing_file_doc = None

    for doc in db.collection("files").where("owner", "==", user_id).stream():
        data = doc.to_dict()

        if (
            data.get("name") == file_name and
            (data.get("folder_id") or None) == current_folder
        ):
            existing_file_doc = doc
            break

    if existing_file_doc:
        old_data = existing_file_doc.to_dict()

        old_blob = bucket.blob(old_data["storage_name"])

        if old_blob.exists():
            old_blob.delete()

        db.collection("files").document(existing_file_doc.id).delete()

    storage_name = f"{user_id}/{file_hash}_{file_name}"

    blob = bucket.blob(storage_name)

    blob.upload_from_string(
        file_bytes,
        content_type=file.content_type
    )

    folder_path = "/"

    if current_folder:
        folder_doc = db.collection("folders").document(current_folder).get()

        if folder_doc.exists:
            folder_data = folder_doc.to_dict()
            folder_path = folder_data.get("path", "/")

    db.collection("files").add({
        "name": file_name,
        "storage_name": storage_name,
        "folder_id": current_folder,
        "path": f"{folder_path}/{file_name}" if folder_path != "/" else f"/{file_name}",
        "hash": file_hash,
        "owner": user_id,
        "shared_with": []
    })

    return RedirectResponse(
        get_redirect_url(current_folder),
        status_code=status.HTTP_302_FOUND
    )


@app.get("/delete-file/{file_id}")
async def delete_file(request: Request, file_id: str):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    file_ref = db.collection("files").document(file_id)
    file_doc = file_ref.get()

    if file_doc.exists:
        file_data = file_doc.to_dict()

        if file_data.get("owner") != user_id:
            return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

        current_folder = file_data.get("folder_id") or None
        storage_name = file_data.get("storage_name")

        blob = bucket.blob(storage_name)

        if blob.exists():
            blob.delete()

        file_ref.delete()

        return RedirectResponse(
            get_redirect_url(current_folder),
            status_code=status.HTTP_302_FOUND
        )

    return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)


@app.get("/download-file/{file_id}")
async def download_file(request: Request, file_id: str):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]
    user_email = user_token.get("email")

    file_doc = db.collection("files").document(file_id).get()

    if not file_doc.exists:
        return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

    file_data = file_doc.to_dict()

    allowed = (
        file_data.get("owner") == user_id or
        user_email in file_data.get("shared_with", [])
    )

    if not allowed:
        return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

    blob = bucket.blob(file_data["storage_name"])

    temp_file = tempfile.NamedTemporaryFile(delete=False)
    blob.download_to_filename(temp_file.name)

    return FileResponse(
        temp_file.name,
        media_type="application/octet-stream",
        filename=file_data["name"]
    )


@app.get("/global-duplicates", response_class=HTMLResponse)
async def global_duplicates(request: Request):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    hash_map = {}

    for doc in db.collection("files").where("owner", "==", user_id).stream():
        data = doc.to_dict()
        data["id"] = doc.id

        file_hash = data.get("hash")

        if file_hash:
            if file_hash not in hash_map:
                hash_map[file_hash] = []

            hash_map[file_hash].append(data)

    duplicates = []

    for file_hash, file_list in hash_map.items():
        if len(file_list) > 1:
            duplicates.extend(file_list)

    return templates.TemplateResponse(
        request=request,
        name="duplicates.html",
        context={
            "duplicates": duplicates
        }
    )


@app.post("/share-file/{file_id}")
async def share_file(request: Request, file_id: str):
    token = request.cookies.get("token")
    user_token = validate_firebase_token(token)

    if not user_token:
        return RedirectResponse("/", status_code=status.HTTP_302_FOUND)

    user_id = user_token["user_id"]

    form = await request.form()
    email = form.get("email")

    file_ref = db.collection("files").document(file_id)
    file_doc = file_ref.get()

    if file_doc.exists:
        data = file_doc.to_dict()

        if data.get("owner") != user_id:
            return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)

        shared_with = data.get("shared_with", [])

        if email and email not in shared_with:
            shared_with.append(email)

        file_ref.update({
            "shared_with": shared_with
        })

        current_folder = data.get("folder_id") or None

        return RedirectResponse(
            get_redirect_url(current_folder),
            status_code=status.HTTP_302_FOUND
        )

    return RedirectResponse("/dashboard", status_code=status.HTTP_302_FOUND)


@app.get("/logout")
async def logout():
    response = RedirectResponse("/", status_code=status.HTTP_302_FOUND)
    response.delete_cookie("token")
    return response