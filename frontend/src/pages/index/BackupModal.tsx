import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button, Checkbox, Modal, message } from 'antd';
import { DownloadOutlined, UploadOutlined } from '@ant-design/icons';

import { HttpUtil, PromiseUtil } from '@/utils';
import './BackupModal.css';

interface BusyEvent {
  busy: boolean;
  tip?: string;
}

interface BackupModalProps {
  open: boolean;
  basePath: string;
  onClose: () => void;
  onBusy: (e: BusyEvent) => void;
}

export default function BackupModal({
  open,
  basePath: _basePath,
  onClose,
  onBusy,
}: BackupModalProps) {
  const { t } = useTranslation();
  const isPostgres = window.X_UI_DB_TYPE === 'postgres';
  const [keepHostSettings, setKeepHostSettings] = useState(true);

  const [full, setFull] = useState<boolean | null>(null);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setFull(null);
    void HttpUtil.get('/panel/api/server/fullBackupAvailable', undefined, { silent: true }).then(result => {
      if (active) setFull(Boolean(result?.success && (result.obj as { available?: boolean })?.available));
    }).catch(() => { if (active) setFull(false); });
    return () => { active = false; };
  }, [open]);

  function exportDb() {
    if (full === null) return;
    window.location.href = (window.X_UI_BASE_PATH || '') + (full ? 'panel/api/server/fullBackup' : 'panel/api/server/getDb');
  }

  function exportMigration() {
    window.location.href = (window.X_UI_BASE_PATH || '') + 'panel/api/server/getMigration';
  }

  function importDb() {
    const fileInput = document.createElement('input');
    fileInput.type = 'file';
    fileInput.accept = full ? '.zip,.dump,.db' : '.dump,.db';
    fileInput.addEventListener('change', async (e) => {
      const dbFile = (e.target as HTMLInputElement).files?.[0];
      if (!dbFile) return;

      if (dbFile.name.toLowerCase().endsWith('.zip')) {
        Modal.confirm({
          title: 'Восстановить панель и встроенную ноду?',
          content: 'Требуются те же домены. Текущие данные будут заменены, перед восстановлением будет сохранена резервная копия. После завершения войдите со старыми данными.',
          onOk: async () => {
            const response = await HttpUtil.post('/panel/api/server/fullRestore', dbFile, {
              headers: { 'Content-Type': 'application/zip' }, timeout: 600000,
            });
            if (!response?.success) { throw new Error('Архив не принят. Проверьте формат и домены.'); }
            message.success('Архив принят. Восстановление выполняется на VPS.');
            onClose();
          },
        });
        return;
      }

      const formData = new FormData();
      formData.append('db', dbFile);
      formData.append('keepHostSettings', String(keepHostSettings));

      onClose();
      onBusy({ busy: true, tip: `${t('pages.index.importDatabase')}…` });

      const upload = await HttpUtil.post('/panel/api/server/importDB', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      if (!upload?.success) {
        onBusy({ busy: false });
        return;
      }

      // importDB schedules the panel restart server-side; wait it out, then reload.
      onBusy({ busy: true, tip: `${t('pages.settings.restartPanel')}…` });
      await PromiseUtil.sleep(5000);
      window.location.reload();
    });
    fileInput.click();
  }

  return (
    <Modal open={open} title={t('pages.index.backupTitle')} footer={null} onCancel={onClose}>
      {isPostgres && (
        <div className="backup-description" style={{ marginBottom: 16 }}>
          {t('pages.index.backupPostgresNote')}
        </div>
      )}
      {full === false && !isPostgres && <div className="backup-description">Полный архив недоступен. Экспорт сохраняет только базу данных панели (.db).</div>}
      <div className="backup-list">
        <div className="backup-item">
          <div className="backup-meta">
            <div className="backup-title">{t('pages.index.exportDatabase')}</div>
            <div className="backup-description">
              {full ? 'Полная резервная копия панели и встроенной ноды (.zip)' : isPostgres
                ? t('pages.index.exportDatabasePgDesc')
                : t('pages.index.exportDatabaseDesc')}
            </div>
          </div>
          <Button
            type="primary"
            aria-label={t('pages.index.exportDatabase')}
            disabled={full === null}
            onClick={exportDb}
            icon={<DownloadOutlined aria-hidden />}
          />
        </div>

        {isPostgres && (
          <div className="backup-item">
            <div className="backup-meta">
              <div className="backup-title">{t('pages.index.migrationDownload')}</div>
              <div className="backup-description">{t('pages.index.migrationDownloadPgDesc')}</div>
            </div>
            <Button
              type="primary"
              aria-label={t('pages.index.migrationDownload')}
              onClick={exportMigration}
              icon={<DownloadOutlined aria-hidden />}
            />
          </div>
        )}

        <div className="backup-item">
          <div className="backup-meta">
            <div className="backup-title">{t('pages.index.importDatabase')}</div>
            <div className="backup-description">
              {full ? 'Восстановление из .zip или импорт старой базы .db' : isPostgres
                ? t('pages.index.importDatabasePgDesc')
                : t('pages.index.importDatabaseDesc')}
            </div>
          </div>
          <Button
            type="primary"
            aria-label={t('pages.index.importDatabase')}
            disabled={full === null}
            onClick={importDb}
            icon={<UploadOutlined aria-hidden />}
          />
        </div>

        <div className="backup-item">
          <div className="backup-meta">
            <Checkbox
              checked={keepHostSettings}
              onChange={(e) => setKeepHostSettings(e.target.checked)}
            >
              {t('pages.index.importKeepHostSettings')}
            </Checkbox>
            <div className="backup-description">{t('pages.index.importKeepHostSettingsDesc')}</div>
          </div>
        </div>
      </div>
    </Modal>
  );
}
