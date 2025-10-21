# Aplicação Flask - Scanner de QR Code para Cupons Fiscais
# Migração completa do Streamlit para Flask otimizada para Google Cloud Run
# Preserva toda a lógica de Visão Computacional e gerenciamento de CSV

# === IMPORTAÇÕES ===
import os
import io
import re
import csv
import cv2
import numpy as np
import pandas as pd
from PIL import Image
from pyzbar.pyzbar import decode
from flask import Flask, request, render_template_string, redirect, url_for, send_file, jsonify

# === CONFIGURAÇÕES GLOBAIS ===
app = Flask(__name__)
CSV_DTYPE = {'Chave': str}
ARQUIVO_CHAVES = "chaves.csv"

# === FUNÇÕES REUTILIZADAS DO STREAMLIT (Preservadas Integralmente) ===

def extrair_chave(texto):
    """Extrai chave de acesso (44 dígitos) do texto do QR Code, com múltiplos padrões."""
    try:
        # Padrões comuns de URL de cupom fiscal
        if 'p=' in texto:
            return texto.split("p=")[1].split("|")[0]
        if 'chNFe=' in texto:
            return texto.split("chNFe=")[1].split("&")[0]
        
        # Buscar 44 dígitos (padrão NF-e/NFC-e)
        match = re.search(r'\d{44}', texto)
        return match.group() if match else None
    except Exception:
        return None

def salvar_dados(chave):
    """Salva chave no CSV se não existir, garantindo formato de texto."""
    
    # Normaliza a chave para salvar como STRING com aspas simples (força texto no Excel)
    chave_str = "'" + str(chave).strip()
    
    if os.path.exists(ARQUIVO_CHAVES):
        # Lê o CSV forçando TODAS as colunas a serem string
        df = pd.read_csv(ARQUIVO_CHAVES, dtype=str, encoding='utf-8-sig')
        
        # Verifica se a chave já existe (comparação como string)
        if 'Chave' in df.columns and chave_str in df['Chave'].astype(str).values:
            return False  # Já existe
        
        # Adiciona nova linha garantindo tipo STRING
        nova_linha = pd.DataFrame({'Chave': [chave_str]})
        df = pd.concat([df, nova_linha], ignore_index=True)
    else:
        # Cria DataFrame inicial com tipo STRING explícito
        df = pd.DataFrame({'Chave': [chave_str]})
    
    # Força TODAS as colunas como string antes de salvar
    df = df.astype(str)
    
    # Salva o CSV com aspas em TODOS os valores (força texto)
    df.to_csv(ARQUIVO_CHAVES, index=False, encoding='utf-8-sig', quoting=csv.QUOTE_ALL)
    
    return True

def processar_imagem(img_pil):
    """
    Aplica técnicas (filtros, rotações e escalas) para maximizar detecção de QR Code
    """
    img_array = np.array(img_pil)
    if img_array.shape[2] == 4:
        img_array = cv2.cvtColor(img_array, cv2.COLOR_RGBA2RGB)
    
    tecnicas = []
    gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
    
    # Técnicas básicas
    tecnicas.append(("Original", img_array))
    tecnicas.append(("Cinza", gray))
    
    # Técnicas OpenCV (Filtros)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    tecnicas.append(("Otsu", otsu))
    
    adaptivo = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
    tecnicas.append(("Adaptativo", adaptivo))
    
    equalizado = cv2.equalizeHist(gray)
    tecnicas.append(("Equalizado", equalizado))
    
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    clahe_img = clahe.apply(gray)
    tecnicas.append(("CLAHE", clahe_img))
    
    bilateral = cv2.bilateralFilter(gray, 9, 75, 75)
    tecnicas.append(("Bilateral", bilateral))
    
    # Rotações e escalas
    todas_tentativas = []
    for nome, img in tecnicas:
        # Testa rotações de 0°, 90°, 180°, 270°
        for angulo in [0, 90, 180, 270]:
            if angulo == 0:
                img_rot = img
            else:
                img_rot = np.rot90(img, k=angulo//90)
            
            todas_tentativas.append((f"{nome}_{angulo}°", img_rot))
            
            # Testa escalas
            for escala in [0.7, 1.5]:
                try:
                    h, w = img_rot.shape[:2]
                    novo_w, novo_h = int(w * escala), int(h * escala)
                    # Use INTER_CUBIC para ampliação, INTER_AREA para redução (mais adequado)
                    interp = cv2.INTER_CUBIC if escala > 1 else cv2.INTER_AREA
                    img_esc = cv2.resize(img_rot, (novo_w, novo_h), interpolation=interp)
                    todas_tentativas.append((f"{nome}_{angulo}°_{escala}x", img_esc))
                except Exception:
                    continue # Ignora se a imagem for muito pequena
    
    return todas_tentativas

def ler_qr_code(img_pil):
    """
    Tenta ler QR Code com PyZBar na imagem original 
    e em todas as imagens processadas (filtros, rotações, escalas).
    """
    # Tentar original primeiro
    resultado = decode(img_pil)
    if resultado:
        return resultado, "Original", 1
    
    # Aplicar todas as técnicas de pré-processamento
    tentativas = processar_imagem(img_pil)
    
    for i, (nome, img) in enumerate(tentativas, 2):
        try:
            # Converte array numpy processado para imagem PIL (requisito PyZBar)
            if len(img.shape) == 2: # Grayscale
                img_proc = img.astype('uint8') if img.dtype != np.uint8 else img
                img_pil_proc = Image.fromarray(img_proc, mode='L')
            else: # Color (RGB)
                img_proc = img.astype('uint8') if img.dtype != np.uint8 else img
                img_pil_proc = Image.fromarray(img_proc)
            
            resultado = decode(img_pil_proc)
            if resultado:
                # Retorna apenas o resultado, nome do método e tentativas
                return resultado, nome, i
        except Exception:
            continue
    
    return None, f"Falhou após {len(tentativas)+1} tentativas", len(tentativas)+1

# === TEMPLATE HTML INTEGRADO (Bootstrap 5) ===

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Scanner QR Code - Cupons Fiscais</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.10.0/font/bootstrap-icons.css" rel="stylesheet">
    <style>
        .upload-area {
            border: 3px dashed #007bff;
            border-radius: 10px;
            padding: 40px;
            text-align: center;
            background-color: #f8f9fa;
            transition: all 0.3s ease;
        }
        .upload-area:hover {
            border-color: #0056b3;
            background-color: #e3f2fd;
        }
        .qr-results {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border-radius: 15px;
            padding: 20px;
            margin: 20px 0;
        }
        .table-container {
            max-height: 400px;
            overflow-y: auto;
            border: 1px solid #dee2e6;
            border-radius: 10px;
        }
        .navbar-brand {
            font-weight: bold;
        }
        .btn-camera {
            background: linear-gradient(45deg, #ff6b6b, #ee5a24);
            border: none;
            color: white;
            font-weight: bold;
        }
        .btn-camera:hover {
            background: linear-gradient(45deg, #ee5a24, #ff6b6b);
            color: white;
        }
    </style>
</head>
<body class="bg-light">
    <!-- Navbar -->
    <nav class="navbar navbar-expand-lg navbar-dark bg-primary">
        <div class="container">
            <a class="navbar-brand" href="/">
                <i class="bi bi-qr-code-scan"></i> Scanner QR Code
            </a>
            <span class="navbar-text">
                <i class="bi bi-receipt"></i> Cupons Fiscais
            </span>
        </div>
    </nav>

    <div class="container mt-4">
        
        <!-- Alertas de Feedback -->
        {% if status %}
            {% if status == 'saved' %}
                <div class="alert alert-success alert-dismissible fade show" role="alert">
                    <i class="bi bi-check-circle-fill"></i>
                    <strong>Sucesso!</strong> Chave <code>{{ key }}</code> salva com sucesso!
                    <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                </div>
            {% elif status == 'duplicate' %}
                <div class="alert alert-warning alert-dismissible fade show" role="alert">
                    <i class="bi bi-exclamation-triangle-fill"></i>
                    <strong>Atenção!</strong> Chave <code>{{ key }}</code> já existe no registro.
                    <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                </div>
            {% elif status == 'no_key' %}
                <div class="alert alert-danger alert-dismissible fade show" role="alert">
                    <i class="bi bi-x-circle-fill"></i>
                    <strong>Erro!</strong> QR Code detectado, mas chave de 44 dígitos não encontrada.
                    <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                </div>
            {% elif status == 'no_qr' %}
                <div class="alert alert-danger alert-dismissible fade show" role="alert">
                    <i class="bi bi-x-circle-fill"></i>
                    <strong>Erro!</strong> Nenhum QR Code detectado na imagem após múltiplas tentativas.
                    <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                </div>
            {% endif %}
        {% endif %}

        <!-- Header Principal -->
        <div class="row mb-4">
            <div class="col-12">
                <div class="card border-0 shadow-sm">
                    <div class="card-body text-center">
                        <h1 class="card-title text-primary">
                            <i class="bi bi-camera-fill"></i> Scanner de QR Code
                        </h1>
                        <p class="card-text text-muted">
                            Sistema avançado com Visão Computacional para extração de chaves de cupons fiscais (44 dígitos)
                        </p>
                    </div>
                </div>
            </div>
        </div>

        <!-- Upload de Imagem -->
        <div class="row mb-4">
            <div class="col-12">
                <div class="card border-0 shadow-sm">
                    <div class="card-header bg-primary text-white">
                        <h5 class="mb-0">
                            <i class="bi bi-cloud-upload-fill"></i> Upload de Imagem
                        </h5>
                    </div>
                    <div class="card-body">
                        <form method="POST" enctype="multipart/form-data">
                            <div class="upload-area mb-3">
                                <input type="file" class="form-control" name="image" accept="image/*" capture="camera" required>
                                <div class="mt-3">
                                    <i class="bi bi-camera2 fs-1 text-primary"></i>
                                    <p class="mt-2 mb-0 text-muted">
                                        <strong>Escolha uma imagem</strong> ou use a câmera do celular
                                    </p>
                                    <small class="text-muted">Formatos: JPG, JPEG, PNG</small>
                                </div>
                            </div>
                            <div class="text-center">
                                <button type="submit" class="btn btn-camera btn-lg px-4">
                                    <i class="bi bi-search"></i> Analisar QR Code
                                </button>
                            </div>
                        </form>
                    </div>
                </div>
            </div>
        </div>

        <!-- Visualização das Chaves Salvas -->
        <div class="row">
            <div class="col-12">
                <div class="card border-0 shadow-sm">
                    <div class="card-header bg-success text-white d-flex justify-content-between align-items-center">
                        <h5 class="mb-0">
                            <i class="bi bi-table"></i> Chaves Salvas ({{ total_chaves }})
                        </h5>
                        <div>
                            <a href="/download_csv" class="btn btn-light btn-sm me-2">
                                <i class="bi bi-download"></i> CSV
                            </a>
                            <a href="/clear_keys" class="btn btn-outline-light btn-sm" onclick="return confirm('Tem certeza que deseja limpar todas as chaves?')">
                                <i class="bi bi-trash"></i> Limpar
                            </a>
                        </div>
                    </div>
                    <div class="card-body p-0">
                        {% if chaves_html %}
                            <div class="table-container">
                                {{ chaves_html|safe }}
                            </div>
                        {% else %}
                            <div class="text-center p-4 text-muted">
                                <i class="bi bi-inbox fs-1"></i>
                                <p class="mt-2">Nenhuma chave salva ainda</p>
                            </div>
                        {% endif %}
                    </div>
                </div>
            </div>
        </div>

        <!-- Informações Técnicas -->
        <div class="row mt-4">
            <div class="col-12">
                <div class="card border-0 shadow-sm">
                    <div class="card-header bg-info text-white">
                        <h6 class="mb-0">
                            <i class="bi bi-gear-fill"></i> Tecnologia de Processamento
                        </h6>
                    </div>
                    <div class="card-body">
                        <p class="mb-2">
                            <strong>Algoritmo de Força Bruta:</strong> Aplica múltiplos filtros, rotações (0°, 90°, 180°, 270°) e escalas para maximizar a detecção.
                        </p>
                        <p class="mb-0">
                            <strong>Compatibilidade:</strong> Otimizado para Google Cloud Run com Flask.
                        </p>
                    </div>
                </div>
            </div>
        </div>

    </div>

    <!-- Footer -->
    <footer class="bg-dark text-white text-center py-3 mt-5">
        <div class="container">
            <small>Scanner QR Code - Sistema de Cupons Fiscais | Powered by Flask & OpenCV</small>
        </div>
    </footer>

    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
"""

# === ROTAS FLASK ===

@app.route('/', methods=['GET', 'POST'])
def index():
    """Rota principal - Serve o template HTML e lida com upload de imagens"""
    
    # Parâmetros de query para feedback
    status = request.args.get('status')
    key = request.args.get('key', '')
    
    # Carrega dados do CSV para visualização
    chaves_html = ""
    total_chaves = 0
    
    if os.path.exists(ARQUIVO_CHAVES):
        try:
            df = pd.read_csv(ARQUIVO_CHAVES, dtype=str, encoding='utf-8-sig')
            if not df.empty:
                total_chaves = len(df)
                # Converte para HTML Bootstrap
                chaves_html = df.to_html(
                    classes='table table-striped table-hover mb-0',
                    table_id='chavesTable',
                    escape=False,
                    index=False
                )
        except Exception:
            pass
    
    # Processa POST (upload de imagem)
    if request.method == 'POST':
        if 'image' not in request.files:
            return redirect(url_for('index', status='no_file'))
        
        file = request.files['image']
        if file.filename == '':
            return redirect(url_for('index', status='no_file'))
        
        if file:
            try:
                # Carrega imagem
                img_pil = Image.open(io.BytesIO(file.read()))
                
                # Chama a função de leitura de QR Code (força bruta)
                resultado, metodo, tentativas = ler_qr_code(img_pil)
                
                if resultado:
                    # QR Code detectado
                    texto = resultado[0].data.decode('utf-8')
                    chave = extrair_chave(texto)
                    
                    if chave:
                        # Chave extraída com sucesso
                        if salvar_dados(chave):
                            # Nova chave salva
                            return redirect(url_for('index', status='saved', key=chave[-8:]))
                        else:
                            # Chave duplicada
                            return redirect(url_for('index', status='duplicate', key=chave[-8:]))
                    else:
                        # QR detectado mas sem chave válida
                        return redirect(url_for('index', status='no_key'))
                else:
                    # Nenhum QR Code detectado
                    return redirect(url_for('index', status='no_qr'))
                    
            except Exception:
                return redirect(url_for('index', status='error'))
    
    # Renderiza template
    return render_template_string(
        HTML_TEMPLATE,
        status=status,
        key=key,
        chaves_html=chaves_html,
        total_chaves=total_chaves
    )

@app.route('/download_csv')
def download_csv():
    """Rota para download do arquivo CSV"""
    if os.path.exists(ARQUIVO_CHAVES):
        return send_file(
            ARQUIVO_CHAVES,
            as_attachment=True,
            download_name='chaves_cupons_fiscais.csv',
            mimetype='text/csv'
        )
    else:
        # Cria CSV vazio se não existir
        df_vazio = pd.DataFrame({'Chave': []})
        df_vazio.to_csv(ARQUIVO_CHAVES, index=False, encoding='utf-8-sig')
        return send_file(
            ARQUIVO_CHAVES,
            as_attachment=True,
            download_name='chaves_cupons_fiscais.csv',
            mimetype='text/csv'
        )

@app.route('/clear_keys')
def clear_keys():
    """Rota para limpar todas as chaves do CSV"""
    if os.path.exists(ARQUIVO_CHAVES):
        os.remove(ARQUIVO_CHAVES)
    return redirect(url_for('index', status='cleared'))

@app.route('/health')
def health():
    """Health check para Cloud Run"""
    return jsonify({"status": "healthy", "service": "qr-scanner"})

# === INICIALIZAÇÃO (Compatível com Google Cloud Run) ===

if __name__ == '__main__':
    # Configuração para Google Cloud Run
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, debug=False)