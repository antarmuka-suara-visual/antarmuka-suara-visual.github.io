-- Database v8, 10 dosen + alias. Hanya untuk database BARU.
BEGIN TRANSACTION;
CREATE TABLE alias_tujuan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT NOT NULL COLLATE NOCASE UNIQUE,
    ruangan_id INTEGER NOT NULL,
    FOREIGN KEY (ruangan_id) REFERENCES ruangan(id)
);
INSERT INTO "alias_tujuan" VALUES(1,'lobi',1);
INSERT INTO "alias_tujuan" VALUES(2,'kembali ke lobi',1);
INSERT INTO "alias_tujuan" VALUES(3,'balik ke lobi',1);
INSERT INTO "alias_tujuan" VALUES(4,'teknik elektro',2);
INSERT INTO "alias_tujuan" VALUES(5,'ruang teknik elektro',2);
INSERT INTO "alias_tujuan" VALUES(6,'ruang elektro',2);
INSERT INTO "alias_tujuan" VALUES(7,'elektro',2);
INSERT INTO "alias_tujuan" VALUES(10,'ruang pak rian',2);
INSERT INTO "alias_tujuan" VALUES(11,'bertemu pak rian',2);
INSERT INTO "alias_tujuan" VALUES(12,'teknik komputer',3);
INSERT INTO "alias_tujuan" VALUES(13,'ruang teknik komputer',3);
INSERT INTO "alias_tujuan" VALUES(14,'ruang komputer',3);
INSERT INTO "alias_tujuan" VALUES(15,'komputer',3);
INSERT INTO "alias_tujuan" VALUES(18,'ruang pak yani',3);
INSERT INTO "alias_tujuan" VALUES(19,'bertemu pak yani',3);
INSERT INTO "alias_tujuan" VALUES(188,'Dr. Susijanto Tri Rasmana, S.Kom., MT.',3);
INSERT INTO "alias_tujuan" VALUES(189,'Pak Sus',3);
INSERT INTO "alias_tujuan" VALUES(190,'bapak Sus',3);
INSERT INTO "alias_tujuan" VALUES(191,'sus',3);
INSERT INTO "alias_tujuan" VALUES(192,'susijanto',3);
INSERT INTO "alias_tujuan" VALUES(193,'susijanto tri rasmana',3);
INSERT INTO "alias_tujuan" VALUES(194,'Dr. Ubaidillah Umar, S.ST., M.T.',3);
INSERT INTO "alias_tujuan" VALUES(195,'Pak Ubai',3);
INSERT INTO "alias_tujuan" VALUES(196,'bapak Ubai',3);
INSERT INTO "alias_tujuan" VALUES(197,'ubai',3);
INSERT INTO "alias_tujuan" VALUES(198,'ubaidillah',3);
INSERT INTO "alias_tujuan" VALUES(199,'ubaidillah umar',3);
INSERT INTO "alias_tujuan" VALUES(200,'Mohamad Yani, S.ST., M.Phil., Ph.D.',3);
INSERT INTO "alias_tujuan" VALUES(201,'Pak Yani',3);
INSERT INTO "alias_tujuan" VALUES(202,'bapak Yani',3);
INSERT INTO "alias_tujuan" VALUES(203,'yani',3);
INSERT INTO "alias_tujuan" VALUES(204,'mohamad yani',3);
INSERT INTO "alias_tujuan" VALUES(205,'Pangestu Widodo, S.T., M.Kom',3);
INSERT INTO "alias_tujuan" VALUES(206,'Pak Pang',3);
INSERT INTO "alias_tujuan" VALUES(207,'bapak Pang',3);
INSERT INTO "alias_tujuan" VALUES(208,'pang',3);
INSERT INTO "alias_tujuan" VALUES(209,'pangestu',3);
INSERT INTO "alias_tujuan" VALUES(210,'pangestu widodo',3);
INSERT INTO "alias_tujuan" VALUES(211,'Eka Sari Oktarina, S.Kom., M.Eng.',3);
INSERT INTO "alias_tujuan" VALUES(212,'Bu Orin',3);
INSERT INTO "alias_tujuan" VALUES(213,'ibu Orin',3);
INSERT INTO "alias_tujuan" VALUES(214,'orin',3);
INSERT INTO "alias_tujuan" VALUES(215,'eka sari oktarina',3);
INSERT INTO "alias_tujuan" VALUES(216,'Fanda Lyta Suzayanti, S.T., M.T',3);
INSERT INTO "alias_tujuan" VALUES(217,'Bu Fanda',3);
INSERT INTO "alias_tujuan" VALUES(218,'ibu Fanda',3);
INSERT INTO "alias_tujuan" VALUES(219,'fanda',3);
INSERT INTO "alias_tujuan" VALUES(220,'fanda lyta suzayanti',3);
INSERT INTO "alias_tujuan" VALUES(221,'Ardiansyah Al Farouq, S.ST., M.T.',3);
INSERT INTO "alias_tujuan" VALUES(222,'Pak Al',3);
INSERT INTO "alias_tujuan" VALUES(223,'bapak Al',3);
INSERT INTO "alias_tujuan" VALUES(224,'al',3);
INSERT INTO "alias_tujuan" VALUES(225,'al farouq',3);
INSERT INTO "alias_tujuan" VALUES(226,'ardiansyah al farouq',3);
INSERT INTO "alias_tujuan" VALUES(227,'Dr. Moch. Iskandar Riansyah, S.ST., M.T.',2);
INSERT INTO "alias_tujuan" VALUES(228,'Pak Rian',2);
INSERT INTO "alias_tujuan" VALUES(229,'bapak Rian',2);
INSERT INTO "alias_tujuan" VALUES(230,'rian',2);
INSERT INTO "alias_tujuan" VALUES(231,'iskandar riansyah',2);
INSERT INTO "alias_tujuan" VALUES(232,'moch iskandar riansyah',2);
INSERT INTO "alias_tujuan" VALUES(233,'Dr. Chaironi Latif, S.Si',2);
INSERT INTO "alias_tujuan" VALUES(234,'Pak Roni',2);
INSERT INTO "alias_tujuan" VALUES(235,'bapak Roni',2);
INSERT INTO "alias_tujuan" VALUES(236,'roni',2);
INSERT INTO "alias_tujuan" VALUES(237,'chaironi',2);
INSERT INTO "alias_tujuan" VALUES(238,'chaironi latif',2);
INSERT INTO "alias_tujuan" VALUES(239,'Dr. Isa Hafidz, ST., MT.',2);
INSERT INTO "alias_tujuan" VALUES(240,'Pak Isa',2);
INSERT INTO "alias_tujuan" VALUES(241,'bapak Isa',2);
INSERT INTO "alias_tujuan" VALUES(242,'isa',2);
INSERT INTO "alias_tujuan" VALUES(243,'isa hafidz',2);
CREATE TABLE dosen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nama_dosen TEXT NOT NULL UNIQUE,
    jurusan TEXT NOT NULL,
    ruangan_id INTEGER NOT NULL,
    aktif INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (ruangan_id) REFERENCES ruangan(id)
);
INSERT INTO "dosen" VALUES(1,'Dr. Moch. Iskandar Riansyah, S.ST., M.T.','Teknik Elektro',2,1);
INSERT INTO "dosen" VALUES(2,'Mohamad Yani, S.ST., M.Phil., Ph.D.','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(3,'Dr. Susijanto Tri Rasmana, S.Kom., MT.','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(4,'Dr. Ubaidillah Umar, S.ST., M.T.','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(6,'Pangestu Widodo, S.T., M.Kom','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(7,'Eka Sari Oktarina, S.Kom., M.Eng.','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(8,'Fanda Lyta Suzayanti, S.T., M.T','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(9,'Ardiansyah Al Farouq, S.ST., M.T.','Teknik Komputer',3,1);
INSERT INTO "dosen" VALUES(11,'Dr. Chaironi Latif, S.Si','Teknik Elektro',2,1);
INSERT INTO "dosen" VALUES(12,'Dr. Isa Hafidz, ST., MT.','Teknik Elektro',2,1);
CREATE TABLE dosen_alias (
            alias TEXT PRIMARY KEY COLLATE NOCASE, dosen_id INTEGER NOT NULL,
            FOREIGN KEY(dosen_id) REFERENCES dosen(id));
INSERT INTO "dosen_alias" VALUES('Dr. Susijanto Tri Rasmana, S.Kom., MT.',3);
INSERT INTO "dosen_alias" VALUES('Pak Sus',3);
INSERT INTO "dosen_alias" VALUES('bapak Sus',3);
INSERT INTO "dosen_alias" VALUES('sus',3);
INSERT INTO "dosen_alias" VALUES('susijanto',3);
INSERT INTO "dosen_alias" VALUES('susijanto tri rasmana',3);
INSERT INTO "dosen_alias" VALUES('Dr. Ubaidillah Umar, S.ST., M.T.',4);
INSERT INTO "dosen_alias" VALUES('Pak Ubai',4);
INSERT INTO "dosen_alias" VALUES('bapak Ubai',4);
INSERT INTO "dosen_alias" VALUES('ubai',4);
INSERT INTO "dosen_alias" VALUES('ubaidillah',4);
INSERT INTO "dosen_alias" VALUES('ubaidillah umar',4);
INSERT INTO "dosen_alias" VALUES('Mohamad Yani, S.ST., M.Phil., Ph.D.',2);
INSERT INTO "dosen_alias" VALUES('Pak Yani',2);
INSERT INTO "dosen_alias" VALUES('bapak Yani',2);
INSERT INTO "dosen_alias" VALUES('yani',2);
INSERT INTO "dosen_alias" VALUES('mohamad yani',2);
INSERT INTO "dosen_alias" VALUES('Pangestu Widodo, S.T., M.Kom',6);
INSERT INTO "dosen_alias" VALUES('Pak Pang',6);
INSERT INTO "dosen_alias" VALUES('bapak Pang',6);
INSERT INTO "dosen_alias" VALUES('pang',6);
INSERT INTO "dosen_alias" VALUES('pangestu',6);
INSERT INTO "dosen_alias" VALUES('pangestu widodo',6);
INSERT INTO "dosen_alias" VALUES('Eka Sari Oktarina, S.Kom., M.Eng.',7);
INSERT INTO "dosen_alias" VALUES('Bu Orin',7);
INSERT INTO "dosen_alias" VALUES('ibu Orin',7);
INSERT INTO "dosen_alias" VALUES('orin',7);
INSERT INTO "dosen_alias" VALUES('eka sari oktarina',7);
INSERT INTO "dosen_alias" VALUES('Fanda Lyta Suzayanti, S.T., M.T',8);
INSERT INTO "dosen_alias" VALUES('Bu Fanda',8);
INSERT INTO "dosen_alias" VALUES('ibu Fanda',8);
INSERT INTO "dosen_alias" VALUES('fanda',8);
INSERT INTO "dosen_alias" VALUES('fanda lyta suzayanti',8);
INSERT INTO "dosen_alias" VALUES('Ardiansyah Al Farouq, S.ST., M.T.',9);
INSERT INTO "dosen_alias" VALUES('Pak Al',9);
INSERT INTO "dosen_alias" VALUES('bapak Al',9);
INSERT INTO "dosen_alias" VALUES('al',9);
INSERT INTO "dosen_alias" VALUES('al farouq',9);
INSERT INTO "dosen_alias" VALUES('ardiansyah al farouq',9);
INSERT INTO "dosen_alias" VALUES('Dr. Moch. Iskandar Riansyah, S.ST., M.T.',1);
INSERT INTO "dosen_alias" VALUES('Pak Rian',1);
INSERT INTO "dosen_alias" VALUES('bapak Rian',1);
INSERT INTO "dosen_alias" VALUES('rian',1);
INSERT INTO "dosen_alias" VALUES('iskandar riansyah',1);
INSERT INTO "dosen_alias" VALUES('moch iskandar riansyah',1);
INSERT INTO "dosen_alias" VALUES('Dr. Chaironi Latif, S.Si',11);
INSERT INTO "dosen_alias" VALUES('Pak Roni',11);
INSERT INTO "dosen_alias" VALUES('bapak Roni',11);
INSERT INTO "dosen_alias" VALUES('roni',11);
INSERT INTO "dosen_alias" VALUES('chaironi',11);
INSERT INTO "dosen_alias" VALUES('chaironi latif',11);
INSERT INTO "dosen_alias" VALUES('Dr. Isa Hafidz, ST., MT.',12);
INSERT INTO "dosen_alias" VALUES('Pak Isa',12);
INSERT INTO "dosen_alias" VALUES('bapak Isa',12);
INSERT INTO "dosen_alias" VALUES('isa',12);
INSERT INTO "dosen_alias" VALUES('isa hafidz',12);
CREATE TABLE ruangan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nama_ruangan TEXT NOT NULL UNIQUE,
    jurusan TEXT NOT NULL,
    waypoint TEXT NOT NULL UNIQUE,
    aktif INTEGER NOT NULL DEFAULT 1
);
INSERT INTO "ruangan" VALUES(1,'Lobi','Umum','wp_lobi',1);
INSERT INTO "ruangan" VALUES(2,'Teknik Elektro','Teknik Elektro','wp_elektro',1);
INSERT INTO "ruangan" VALUES(3,'Teknik Komputer','Teknik Komputer','wp_komputer',1);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('ruangan',3);
INSERT INTO "sqlite_sequence" VALUES('dosen',42);
INSERT INTO "sqlite_sequence" VALUES('alias_tujuan',243);
COMMIT;
