
import os
import sys

# Install fpdf2 if not present
try:
    from fpdf import FPDF
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "fpdf2"])
    from fpdf import FPDF

class GDPRReport(FPDF):
    def header(self):
        self.set_font('Helvetica', 'B', 15)
        self.cell(0, 10, 'Analisi Conformità GDPR - PhysioAI/Humotion', 0, 1, 'C')
        self.ln(10)

    def footer(self):
        self.set_y(-15)
        self.set_font('Helvetica', 'I', 8)
        self.cell(0, 10, f'Pagina {self.page_no()}', 0, 0, 'C')

    def chapter_title(self, title):
        self.set_font('Helvetica', 'B', 12)
        self.set_fill_color(200, 220, 255)
        self.cell(0, 6, title, 0, 1, 'L', 1)
        self.ln(4)

    def chapter_body(self, body):
        self.set_font('Helvetica', '', 11)
        self.multi_cell(0, 5, body)
        self.ln()

    def bullet_point(self, text):
        self.set_font('Helvetica', '', 11)
        self.cell(10) # Indent
        self.multi_cell(0, 5, f"- {text}")
        self.ln(2)

def create_report():
    pdf = GDPRReport()
    pdf.add_page()
    
    # 1. Introduzione e Contesto
    pdf.chapter_title("1. Introduzione e Contesto del Progetto")
    pdf.chapter_body(
        "Il progetto PhysioAI (Humotion) è una piattaforma Web per l'analisi posturale biomeccanica "
        "basata su intelligenza artificiale. Il sistema raccoglie dati anagrafici, clinici e biometrici "
        "dei pazienti per generare report riabilitativi."
    )
    
    # 2. Tipologie di Dati Trattati
    pdf.chapter_title("2. Categorie di Dati Trattati (Data Mapping)")
    pdf.chapter_body("Il sistema tratta le seguenti categorie di dati:")
    
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(0, 5, "Dati Comuni (PII):", 0, 1)
    pdf.bullet_point("Dati identificativi: Nome, Cognome, Email, Data di Nascita.")
    pdf.bullet_point("Dati fisici: Altezza, Peso, Sesso.")
    
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(0, 5, "Categorie Particolari (Art. 9 GDPR):", 0, 1)
    pdf.bullet_point("Dati biometrici: Video scansioni del paziente, Keypoints scheletrici (x,y,z), Angoli articolari.")
    pdf.bullet_point("Dati relativi alla salute: Patologie pregresse, Obiettivi terapeutici, Note cliniche.")
    pdf.bullet_point("Dati legali: Firma digitale (salvata come immagine Base64).")
    
    # 3. Flussi di Dati e Architettura
    pdf.chapter_title("3. Flussi di Dati e Architettura")
    pdf.chapter_body(
        "L'architettura del sistema comporta i seguenti trasferimenti di dati:"
    )
    pdf.bullet_point("Frontend (Client): Raccolta dati tramite interfaccia Web sicura (HTTPS).")
    pdf.bullet_point("Backend (Google Cloud Run): Elaborazione dei microservizi di analisi (MediaPipe, SMPL).")
    pdf.bullet_point("Database (Firestore): Archiviazione persistente di metadati pazienti e visite.")
    pdf.bullet_point("Storage (Google Cloud Storage): Archiviazione dei file video grezzi (input.webm).")
    pdf.bullet_point("Configurazione Regionale dei Server (Localizzazione Dati):")
    
    # Dettagli Collaudo
    pdf.set_font('Helvetica', '', 11)
    pdf.set_x(20)
    pdf.multi_cell(0, 5, "1. Ambiente di Collaudo: Configurato correttamente in 'europe-west1' (EEA).")
    
    # Dettagli Produzione
    pdf.set_x(20)
    pdf.multi_cell(0, 5, "2. Ambiente di Produzione: Attualmente configurato in 'us-central1' (USA).")
    
    # Warning
    pdf.ln(2)
    pdf.set_font('Helvetica', 'B', 10)
    pdf.set_x(20)
    pdf.multi_cell(0, 5, "AZIONE CRITICA: Prima del rilascio finale (Go-Live), è OBBLIGATORIO migrare l'infrastruttura di Produzione nella regione 'europe-west1' per evitare il trasferimento illecito di dati sanitari extra-UE.")
    pdf.set_font('Helvetica', '', 11)

    # Reset X to default margin for the next chapter
    pdf.set_x(10) 

    # 4. Conformità e Base Giuridica
    pdf.chapter_title("4. Analisi di Conformità e Base Giuridica")
    pdf.chapter_body(
        "Trattandosi di dati sanitari e biometrici, il trattamento è lecito solo in presenza di:"
    )
    pdf.bullet_point("Consenso Esplicito (Art. 9.2.a): L'utente o il paziente deve fornire un consenso documentato. Attualmente il sistema registra un timestamp e una firma.")
    pdf.bullet_point("Finalità di Cura: Il trattamento è necessario per l'erogazione del servizio di analisi posturale.")

    # 5. Rischi e Criticità Rilevate
    pdf.chapter_title("5. Criticità e Raccomandazioni Tecniche")
    pdf.chapter_body(
        "Dall'analisi del codice sono emerse le seguenti criticità da indirizzare:"
    )
    
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(0, 5, "Sicurezza dei Dati (Storage):", 0, 1)
    pdf.bullet_point("Protocollo di Cancellazione Immediata: Il sistema è stato configurato per eliminare automaticamente il video grezzo (input.webm) nel momento esatto in cui l'ultimo microservizio completa l'analisi. Il dato video persiste solo per il tempo tecnico di elaborazione (pochi secondi), garantendo la massima minimizzazione dei dati.")
    pdf.bullet_point("La firma digitale è salvata come stringa Base64 nel DB. Si consiglia di cifrare questo campo o salvarlo in uno storage protetto con audit log.")
    
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(0, 5, "Diritti dell'Interessato:", 0, 1)
    pdf.bullet_point("Diritto all'Oblio: Assicurarsi che la cancellazione di un paziente (deletePatient) rimuova a cascata anche i video su Cloud Storage e i report.")
    pdf.bullet_point("Portabilità: I dati devono essere esportabili in formato leggibile.")

    output_path = "Analisi_GDPR_PhysioAI.pdf"
    pdf.output(output_path)
    print(f"PDF generato con successo: {os.path.abspath(output_path)}")

if __name__ == "__main__":
    create_report()
